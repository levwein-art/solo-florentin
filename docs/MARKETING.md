# Маркетинг: посты и карусели для Facebook, Instagram, Threads

Раздел `/admin/marketing`. Черновик поста делается из статьи блога (кнопка «Сделать карусель» или
автоматически раз в день) или из темы. Сотрудник правит слайды и подпись, одобряет, и пост уходит в соцсети
сразу или в назначенное время.

## Как работает

1. **Текст.** Claude пишет 5–7 слайдов (обложка → по одной мысли на слайд → призыв), подпись, хештеги и
   описание фона. Только факты из статьи/темы и нашего каталога. Без ключа Claude слайды берутся из
   заголовков `##` статьи.
2. **Картинки.** `app/slides.py` рисует слайды 1080×1350 (4:5, JPEG) шрифтом Inter. Обложка — хук с меткой (E-VISA · INDIA), слайды с номером, заголовком и 2–4 пунктами (кегль подбирается, чтобы не было пустот), последний — что мы делаем, цена «от … €» из каталога и адрес сайта. Картинка на каждом слайде — от Google Gemini по теме и стране (мотивы в `COUNTRY_MOTIFS`/`TOPIC_MOTIFS`), без ключа — цвета флага страны и значок темы. Текст накладывает наш код: без опечаток и в одном стиле.
   поэтому в DE/RU нет опечаток и стиль одинаковый. Фон обложки по желанию генерирует Google Gemini
   (Nano Banana, `app/imagegen.py`) по описанию без текста; без ключа — фирменный градиент.
3. **Проверка.** На странице поста видно все слайды и точный текст для каждой сети (Instagram — «ссылка в
   профиле», Threads — до 500 знаков со ссылкой, Facebook — ссылка и хештеги). Любая правка одобренного поста
   возвращает его в черновики.
4. **Публикация** (`app/marketing.py`). Facebook: фото без публикации → один пост с `attached_media`.
   Instagram: контейнеры `is_carousel_item` → `CAROUSEL` → `media_publish`. Threads: то же через
   `graph.threads.net`. Meta забирает картинки по ссылке `/media/social/<токен>/<n>.jpg`; черновики по ней не
   отдаются. Если одна сеть упала, пост в статусе «Ошибка», повтор отправляет только в неё.
5. **Фон.** Каждые 10 минут — одобренные посты с наступившим временем; раз в сутки — черновики из статей
   блога за последние 3 дня (языки `MARKETING_LANGS`) и продление токена Threads (за 20 дней до конца).

## Тестовый режим

По умолчанию `MARKETING_LIVE=0`: кнопка «Опубликовать сейчас» ничего не отправляет, а записывает, что ушло бы.
Рабочий режим включает суперадмин в «Подключения → Meta».

## Настройки

В `/admin/integrations`:
- **Meta**: App ID/secret, Page ID, долгоживущий Page token (он же для Instagram), Instagram Business Account ID,
  Threads user ID и token, переключатели «черновики каждый день» и «рабочий режим».
- **Google AI**: ключ AI Studio и модель картинок (по умолчанию `gemini-3.1-flash-image`; «Проверить»
  показывает, доступна ли модель, и список моделей картинок).

Env: `MARKETING_LIVE`, `MARKETING_AUTODRAFT` (1), `MARKETING_LANGS` (`ru,de`), `META_GRAPH_VERSION` (`v23.0`).

## Meta-приложение: права

- Facebook-страница + Instagram: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`,
  `instagram_basic`, `instagram_content_publish`, `business_management`.
- Threads (отдельный use case): `threads_basic`, `threads_content_publish`.
- Пока пользуются только админы/тестеры приложения, App Review не нужен. Рекламный API (`ads_management`) —
  отдельный шаг позже.

Лимиты: Instagram — до 10 картинок в карусели и ограниченное число публикаций через API в сутки; Threads — до
20 картинок, 500 знаков текста.

## Демо-приложение для Meta: meta.soloflorentin.de

Простой интерфейс на английском для проверяющих Meta (App Review) — без нашей сложной админки
(`app/metaapp.py`, `app/routes_metaapp.py`, шаблоны `templates/meta/`). Запросы на домен `meta.*` middleware
переписывает на `/_meta/…`; с основного домена эти страницы недоступны.

- `/` — что делает приложение, вход через Facebook (страницы + Instagram) и Threads, карточка-картинка,
  публикация на выбранную страницу / в Instagram / Threads, «Disconnect and delete my data».
- Login configuration (Facebook Login for Business → Configurations) → поле «Login configuration ID»; без него вход идёт со scope.
- `/privacy`, `/terms`, `/data-deletion` — для полей Privacy Policy URL, Terms of Service URL, User data deletion; `/impressum` и `/datenschutz` — те же шаблоны, что на основном сайте (`legal/*.html` с `base_tpl`).
- `POST /data-deletion` — Data Deletion Request Callback (signed_request), `POST /deauthorize` — Deauthorize Callback.
- Redirect URI для Facebook Login и Threads: `https://meta.soloflorentin.de/callback/facebook` и `…/callback/threads`.
- Токены хранятся зашифрованными (`meta_connections`), удаляются по кнопке, по запросу Meta и через 90 дней без использования.
- Нужны в «Подключениях → Meta»: App ID/secret и Threads App ID/secret.
