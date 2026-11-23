# Стратегии развёртывания Locals

Все команды выполняются из корня репозитория в WSL. Envoy Gateway, VictoriaMetrics и Grafana уже настроены. Перед записью каждой стратегии показывай её манифест, терминал с ответами и Grafana. Каждую стадию держи 75–90 секунд: графики усредняются за минуту.

## Подготовка

Если minikube остановлен, выполни `minikube start -p minikube`.

**Сказать:** «Готовлю две версии Locals и направляю исходный трафик на v1.»

```bash
mkdir -p k8s/deploy-strategies/logs
kubectl apply -f k8s/deploy-strategies/00-gatewayclass.yaml -f k8s/deploy-strategies/01-gateway.yaml
kubectl apply -f k8s/06-backend.yaml -f k8s/deploy-strategies/app/app-v1.yaml -f k8s/deploy-strategies/app/app-v2.yaml
kubectl rollout status deployment/app -n locals --timeout=300s
kubectl rollout status deployment/app-v2 -n locals --timeout=300s
kubectl apply -f k8s/deploy-strategies/02-httproute.yaml
```

Deployment `app` содержит две реплики v1. Service `app` используется при Rolling, Service `app-v1` выбирает только поды v1. Отдельный Deployment и Service `app-v2` обслуживают v2; селекторы Deployment не пересекаются. Обе версии используют существующие PostgreSQL, MinIO и Secret.

В отдельном терминале открой Grafana и оставь команду работать. Если туннель на 3001 уже открыт, используй его.

**Сказать:** «Открываю Grafana, чтобы наблюдать RPS по версиям и долю обработок v2.»

```bash
kubectl port-forward -n monitoring service/grafana 3001:80
```

Открой [дашборд стратегий](http://localhost:3001/d/locals-deploy-strategies), войди со своими текущими учётными данными. Панели показывают RPS по версиям и долю v2 среди обработок backend. Источник — VictoriaMetrics; считаются только запросы к `/api/v1/health/version`.

## Трафик и логи

В другом терминале запусти генератор, как в demo семинариста, и оставь работать на время переключений:

**Сказать:** «Запускаю непрерывные запросы через Envoy. В ответах видны версия приложения и HTTP-статус.»

```bash
bash k8s/deploy-strategies/traffic.sh
```

Он сам найдёт Service нашего Envoy, откроет туннель на 18080 или использует уже работающий, будет отправлять безопасный GET версии и печатать время, JSON ответа и HTTP-статус. Вывод сохраняется в файл `logs/<дата>-traffic.log`; путь печатается при запуске. Ctrl+C останавливает генератор и только туннель, который он открыл сам. Маршруты при остановке не изменяются.

Для фиксированной выборки можно выполнить `bash k8s/deploy-strategies/traffic.sh 500`; интервал задаётся через `RATE=0.1`.

В терминале, где будешь применять манифесты, включи сохранение команд и их вывода:

**Сказать:** «Включаю сохранение команд и их вывода в лог демонстрации.»

```bash
script -q -f -a k8s/deploy-strategies/logs/commands.log
```

После всех демонстраций команда `exit` завершит эту запись терминала.

## 1. Rolling

Один Deployment постепенно заменяет поды v1 на v2. HTTPRoute остаётся направлен в Service `app`. `maxSurge: 1` разрешает дополнительную реплику, `maxUnavailable: 0` сохраняет необходимое число доступных реплик, `minReadySeconds: 15` делает переход заметным.

Исходная версия:

**Сказать:** «Для Rolling начинаю с двух реплик v1. Маршрут направлен в общий Service приложения.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/rolling/01-app-v1.yaml
kubectl rollout status deployment/app -n locals --timeout=300s
kubectl apply -f k8s/deploy-strategies/02-httproute.yaml
```

В отдельном терминале наблюдай за подами и сохраняй изменения:

**Сказать:** «Наблюдаю за готовностью подов, их версиями и образами во время обновления.»

```bash
kubectl get pods -n locals -l app=app -w -o 'custom-columns=NAME:.metadata.name,READY:.status.containerStatuses[0].ready,VERSION:.metadata.labels.version,IMAGE:.spec.containers[0].image' | tee -a k8s/deploy-strategies/logs/rolling-pods.log
```

Начни запись, покажи ответы v1 и график, затем обнови Deployment:

**Сказать:** «Обновляю Deployment до v2. Новые поды постепенно заменяют старые, сохраняя доступные реплики.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/rolling/02-app-v2.yaml
kubectl rollout status deployment/app -n locals --timeout=300s
```

Во время замены видны поды обеих версий и смешанные ответы v1/v2. После завершения все ответы — v2. Дай графику ещё 75 секунд показать итог. Наблюдение за подами можно остановить Ctrl+C.

## 2. Blue/Green

Перед началом верни Deployment `app` на v1. Это подготовка, после которой переключаются только маршруты, а обе версии остаются запущены.

**Сказать:** «Готовлю Blue/Green: обе версии запущены, весь трафик пока направлен на Blue — v1.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/rolling/01-app-v1.yaml
kubectl rollout status deployment/app -n locals --timeout=300s
kubectl apply -f k8s/deploy-strategies/app/app-v1.yaml -f k8s/deploy-strategies/app/app-v2.yaml
kubectl rollout status deployment/app-v2 -n locals --timeout=300s
kubectl apply -f k8s/deploy-strategies/strategies/blue-green/httproute-blue.yaml
kubectl get pods -n locals -l 'app in (app,app-v2)' -L version
```

Blue — v1, Green — v2. Покажи исходные ответы v1, затем переключи весь трафик на v2:

**Сказать:** «Переключаю весь трафик на Green — v2, изменяя только HTTPRoute.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/blue-green/httproute-green.yaml
```

Покажи ответы v2 и изменение графика. Затем выполни откат:

**Сказать:** «Выполняю откат на Blue — v1. Обе версии продолжают работать, поды пересоздавать не требуется.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/blue-green/httproute-blue.yaml
```

Клиент снова получает v1, поды при переключении и откате не заменяются. Переход на графике сглажен окном `rate(...[1m])`; момент переключения виден в ответах генератора.

## 3. Canary

После Blue/Green обе версии уже готовы. В манифестах меняются только веса `backendRefs` одного HTTPRoute. Применяй блоки по очереди, оставляя 75–90 секунд для трафика и графика на каждом этапе.

**Сказать:** «Начинаю Canary: задаю 90% трафика на v1 и 10% на v2.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/canary/httproute-90-10.yaml
```

Ожидаем около 90% v1 и 10% v2.

**Сказать:** «Увеличиваю долю новой версии: теперь веса v1 и v2 равны.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/canary/httproute-50-50.yaml
```

Ожидаем примерно поровну v1 и v2.

**Сказать:** «Завершаю Canary: направляю 100% трафика на v2.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/canary/httproute-0-100.yaml
```

Ожидаем только v2. Веса задают вероятности, поэтому фактические проценты в конечной выборке могут отличаться. Для отдельной выборки из 500 ответов на каждом весе можно запустить следующий блок, пока этот вес активен:

**Сказать:** «Собираю отдельную выборку из 500 ответов, чтобы оценить фактическое распределение версий.»

```bash
RATE=0.1 LOG_FILE=k8s/deploy-strategies/logs/canary-90-10.log bash k8s/deploy-strategies/traffic.sh 500
```

Для других весов используй имена `canary-50-50.log` и `canary-0-100.log`. Количество успешных ответов каждой версии:

**Сказать:** «Считаю успешные ответы каждой версии. Фактическая доля может отличаться от весов из-за случайного выбора.»

```bash
rg -c '"release_id":"v1".*HTTP=200' k8s/deploy-strategies/logs/canary-90-10.log
rg -c '"release_id":"v2".*HTTP=200' k8s/deploy-strategies/logs/canary-90-10.log
```

## 4. A/B по заголовку

**Сказать:** «Проверяю A/B: без заголовка запрос получает v1, с x-user-group: beta — v2.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/ab/httproute-ab.yaml
curl -i http://127.0.0.1:18080/api/v1/health/version
curl -i -H 'x-user-group: beta' http://127.0.0.1:18080/api/v1/health/version
```

Первый запрос должен вернуть v1, второй — v2. Контроллер выбирает backend по заголовку, а не случайной доле. Основной генератор без заголовка продолжает получать v1.

Чтобы показать обе аудитории на графике, в ещё одном терминале запусти поток beta:

**Сказать:** «Запускаю поток beta-аудитории. Она получает v2, а обычная аудитория продолжает получать v1.»

```bash
HEADER='x-user-group: beta' bash k8s/deploy-strategies/traffic.sh
```

Покажи ответы beta=v2 и обычные ответы v1. После демонстрации останови beta-генератор Ctrl+C, основной поток оставь работать.

## 5. Shadow

**Сказать:** «Включаю Shadow: основной запрос обслуживает v1, а его безопасная GET-копия отправляется в v2.»

```bash
kubectl apply -f k8s/deploy-strategies/strategies/shadow/httproute-shadow.yaml
kubectl get pods -n locals -l app=app-v2 -L version
curl -i http://127.0.0.1:18080/api/v1/health/version
```

Клиент получает v1. Копия GET endpoint версии поступает в v2, её ответ клиенту не возвращается. Покажи обработку копий по логам v2:

**Сказать:** «Показываю обработку копий в логах v2, пока клиентский генератор продолжает получать ответы v1.»

```bash
kubectl logs -n locals -l app=app-v2 -c backend --since=10s --tail=-1 --prefix=true --max-log-requests=10 -f | rg --line-buffered '"/api/v1/health/version"' | tee -a k8s/deploy-strategies/logs/shadow-backend-v2.log
```

На записи одновременно должны быть видны ответы v1 в генераторе и новые записи GET в логах подов v2. После наблюдения останови просмотр логов Ctrl+C.

В Shadow график показывает около 50% backend-обработок в v2: на один клиентский запрос выполняются основной запрос и копия. При этом клиент получает 100% ответов v1. Зеркалирование в манифесте ограничено GET `/api/v1/health/version`, остальные запросы не копируются.

## Завершение и сдача

Верни основной маршрут и исходный Deployment:

**Сказать:** «Завершаю демонстрацию и возвращаю основной маршрут и Deployment на v1.»

```bash
kubectl apply -f k8s/06-backend.yaml -f k8s/deploy-strategies/02-httproute.yaml
kubectl rollout status deployment/app -n locals --timeout=300s
```

Останови генератор трафика Ctrl+C. В терминале с `script` выполни `exit`. Для сдачи сохрани видео, манифесты, JSON дашборда и логи. [Предыдущий проверочный прогон](VERIFICATION.md) сохранён отдельно от новой записи.

Namespace, PVC, PostgreSQL, MinIO и исходные Jobs не удаляются. `reset.sh` и `teardown.sh` семинарского demo здесь не нужны.

## Если потребуется восстановление

При отсутствии образов сначала собери и загрузи их, затем выполняй подготовку из начала README:

**Сказать:** «Для восстановления окружения собираю образы v1 и v2 и загружаю их в minikube.»

```bash
docker build -t locals-backend:v1 --build-arg RELEASE_ID=v1 .
docker build -t locals-backend:v2 --build-arg RELEASE_ID=v2 .
minikube image load locals-backend:v1
minikube image load locals-backend:v2
```

Мониторинг уже настроен. После изменения JSON дашборда или конфигурации сбора его можно обновить отдельно:

**Сказать:** «Обновляю конфигурацию сбора метрик и дашборд в существующем мониторинге.»

```bash
python3 k8s/deploy-strategies/setup-monitoring.py
```

Скрипт сохраняет существующие настройки и datasource Grafana. За основу маршрутов, двух панелей и `traffic.sh` взято demo семинариста; дополнительный kube-prometheus-stack не устанавливается.
