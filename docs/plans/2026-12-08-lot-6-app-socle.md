# Lot 6 : app socle — plan détaillé

**Goal:** l'app Marmotte, une PWA installable, reçoit les alertes et ouvre le live. Elle montre l'état en temps réel et guide la mise en place. Elle gère les destinataires, les réglages et les pannes. Elle explique chaque coupure et sonne elle-même quand le babyphone ne répond plus (issue #8).

**Architecture:** React 19 avec TanStack Router (routes par fichiers) et TanStack Query. Le client de l'API est généré par hey-api à partir du schéma OpenAPI exporté de Django. Le flux SSE écrit l'état dans le cache de Query. La logique délicate vit dans des modules TypeScript sans React, testés seuls : flux, live, diagnostic, alarme, écran allumé, appareil, service worker. Le service worker (vite-plugin-pwa, `injectManifest`) garde l'app en cache et affiche les notifications sur Chrome. `marmotte-web` sert l'app construite.

**Tech Stack:** React 19.3, TypeScript 6.0, Vite 8.4, `@tanstack/react-router` 1.171, `@tanstack/router-plugin` 1.170, `@tanstack/react-query` 5.108, `@hey-api/openapi-ts` 0.99.0 (figée), `vite-plugin-pwa` 2.0 et Workbox 7.4, Vitest 5 et Testing Library, `@playwright/test` 1.65 ; Django 6 et django-ninja 1.8 côté back.

**Spec:** `docs/plans/2026-12-08-lot-6-app-socle-design.md`, validé par l'auteur le 2026-12-08. Aussi :

- `docs/fonctionnel/specs-fonctionnelles.md`, F-04, F-07, F-25, F-29, F-30, F-32 à F-37, F-43, F-56 à F-60 ;
- `docs/technique/choix-techniques-et-architecture.md`, § 13 ;
- les règles du client dans `docs/features/live.md` ;
- le flux SSE dans `docs/features/modes-et-etat.md` ;
- le journal, D112 à D120.

## Global Constraints

- `CLAUDE.md` : code, identifiants et commits en anglais, interface en français ; back typé, ruff, pyright ; tests du back selon `.claude/rules/tests.md`.
- Branche `feat/8-app`. Chaque commit `type(module): description` **attend l'accord de l'auteur** (skill `commit`, une approbation = un commit).
- Versions :
  - `@hey-api/openapi-ts` **`0.99.0` exactement** (pas de `^`) ;
  - les autres paquets en `^` à partir des versions du Tech Stack ;
  - aucune nouvelle dépendance Python ;
  - toute nouvelle dépendance sous licence MIT, Apache 2.0 ou BSD.
- **Commentaires** : chaque usage notable de TanStack porte un lien `//` vers la page précise de sa doc. Sont concernés : route, `beforeLoad`, `validateSearch`, `queryOptions`, `setQueryData`, `dataUpdatedAt`, invalidation, `useMutation`. Les API du navigateur font de même avec MDN : service worker, Push, Notification, `RTCPeerConnection`, `getStats`, Wake Lock, Web Audio, `EventSource`, `visibilitychange`.
- **Aucune requête vers internet depuis l'app** : ni police, ni script, ni image venus d'ailleurs, ni serveur STUN.
- **Code généré** (`frontend/src/api/generated/`, `frontend/src/routeTree.gen.ts`) : versionné, jamais retouché à la main, exclu d'ESLint et de Prettier.
- **Modules sans React** (`src/state/`, `src/live/`, `src/connection/`, `src/device/`, `src/pwa/`) : dépendances injectées (horloge, `fetch`, `EventSource`, `RTCPeerConnection`, `navigator`, `Storage`). Tests avec `vi.useFakeTimers()`. Aucun test n'attend vraiment 1,5 s, 3, 5, 8, 20, 60 ou 120 s.
- **Valeurs** (design) :
  - `REQUEST_TIMEOUT_MS = 8_000`, `OFFER_TIMEOUT_MS = 25_000` ;
  - `SSE_SILENCE_MS = 20_000`, `FROZEN_MS = 3_000`, `LIVE_RETRY_MS = 5_000` ;
  - `NO_VIDEO_RETRY_DELAY_MS = 1_500`, `ICE_GATHERING_MAX_MS = 2_000` ;
  - `DURABLE_CUT_MS = 120_000`, `REOPEN_AFTER_MS = 60_000` ;
  - zoom de 1 à 4 ;
  - `WIDE_QUERY = "(min-width: 900px) and (min-height: 600px)"`.

  Chaque constante est exportée par un seul module :
  - `api/client.ts` : `REQUEST_TIMEOUT_MS`, `OFFER_TIMEOUT_MS` ;
  - `state/stateStream.ts` : `SSE_SILENCE_MS` ;
  - `connection/diagnosis.ts` : `DURABLE_CUT_MS` ;
  - `live/session.ts` : `LIVE_RETRY_MS`, `NO_VIDEO_RETRY_DELAY_MS`, `ICE_GATHERING_MAX_MS` ;
  - `live/progress.ts` : `FROZEN_MS` ;
  - `state/opening.ts` : `REOPEN_AFTER_MS` ;
  - `components/useMediaQuery.ts` : `WIDE_QUERY`.
- **En service** = `state.service !== "none"`, quel que soit `state.mode`.
- **Règles du live** :
  - `iceServers: []`, deux transceivers `recvonly` (vidéo, son), `playsinline` ;
  - une `RTCPeerConnection` et une offre neuves à chaque essai, jamais la même offre deux fois ;
  - `video` lu avant `setRemoteDescription` ;
  - réponse finale `video: false` : pistes son seules ;
  - la nuit, `filter: grayscale(1)`.
- **Clés gardées par l'appareil** (`localStorage`) : `marmotte.phoneId`, `marmotte.deviceName`, `marmotte.welcomeDone`, `marmotte.soundKeptMuted`.
- Aucun secret, aucun nom de domaine réel dans le dépôt.

## Review Focus

1. **Alerte touchée alors que l'app est déjà ouverte sur un autre écran.** Le service worker met la fenêtre devant sur `/live`, et la règle d'ouverture ne la renvoie jamais ailleurs. Tests : tâche 6, `focuses and navigates an open window` ; tâche 14, `opening never leaves /live`.
2. **Téléphone déverrouillé le matin, app laissée sur le live toute la nuit** (caché 8 h). Pas d'alarme ni de « ne répond pas » avant que le flux ait pu revenir ; le live se rouvre. Tests : tâche 8, `hidden time does not count for the alarm` ; tâche 7, `restarting the silence clock gives 20 s again`.
3. **Babyphone qui redémarre en pleine Sieste** (`mode` `starting`, `service` `sieste`). L'app s'ouvre sur le live ; « Terminer la sieste » est là ; l'alarme est armée. Tests : tâche 7, `starting with a service is in service` ; tâche 14, `launch while restarting a sieste goes to the live`.
4. **L'autre parent termine la Sieste pendant que celui-ci regarde le live.** Un bandeau « Sieste terminée » s'affiche, l'écran ne change pas, le live continue. Test : tâche 14, `a change made elsewhere shows a banner and keeps the screen`.
5. **App ouverte en 4G** (adresse du réseau local qui ne répond jamais). Le message de coupure arrive en 8 s au plus, sans rester sur un chargement ; pas d'alarme, faute de contact préalable. Tests : tâche 14, `no answer within 8 s stays on the state with the message` ; tâche 8, `never rings without a contact since opening`.

---

### Task 1: Noms courts des routes et export du schéma

**Files:**
- Create: `backend/marmotte/base/management/__init__.py`, `backend/marmotte/base/management/commands/__init__.py`, `backend/marmotte/base/management/commands/export_api_schema.py`, `backend/marmotte/base/tests/test_api_schema.py`, `frontend/openapi.json`
- Modify: `backend/marmotte/api.py`, `.github/workflows/ci.yml` (job `backend`), `justfile` (recette `api`, partie back)

**Interfaces:**
- Produces :
  - `class MarmotteApi(NinjaAPI)`, dont `get_openapi_operation_id(self, operation: Operation) -> str` rend `operation.view_func.__name__`. `api = MarmotteApi(title="Marmotte", version=__version__)`.
  - `manage.py export_api_schema [--output PATH]` : écrit `json.dumps(api.get_openapi_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"`. Défaut : `<dépôt>/frontend/openapi.json`, calculé depuis `settings.BASE_DIR`.
  - Recette `just api` : `cd backend && uv run python manage.py export_api_schema`, puis `cd frontend && npm run api:generate` (le script vient à la tâche 4).
  - CI, job `backend` : une étape « Le schéma de l'API est à jour ». Elle lance `export_api_schema` avec les variables de l'étape des migrations, puis `git diff --exit-code ../frontend/openapi.json`.

- [ ] **Step 1: Écrire les tests qui échouent** (`TestOperationIds`, `TestExportApiSchema`)
  - `test_operation_ids_are_view_names` : `GET /api/state` → `get_state` ; `POST /api/modes/sieste` → `post_sieste` ; `PATCH /api/phones/{phone_id}` → `patch_phone`.
  - `test_operation_ids_are_unique` : sur tout le schéma.
  - `test_writes_the_served_schema` : `call_command("export_api_schema", output=tmp_path / "s.json")`, puis `json.loads(...) == api.get_openapi_schema()`, et le texte finit par `"\n"`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/base/tests/test_api_schema.py -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter** `MarmotteApi`, la commande, la recette et l'étape de la CI ; exporter `frontend/openapi.json`.
- [ ] **Step 4: Lancer les tests et les contrôles** — Run: `cd backend && uv run pytest -m "not hardware and not model and not bench" && uv run ruff check && uv run ruff format --check && uv run pyright` ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(backend): export the API schema with short operation names`

---

### Task 2: Notification de test

**Files:**
- Modify: `backend/marmotte/notifications/utils/texts.py`, `backend/marmotte/notifications/views/test_notification.py`, leurs tests

**Interfaces:**
- Produces : la notification de test a `navigate_path` `/`. Elle part à **tous les téléphones dont l'abonnement est valide**, destinataires ou non : `enqueue(NotificationKind.TEST, now, to=list(Phone.objects.order_by("id")))`, et `valid_subscriptions` écarte les abonnements invalides. La réponse garde `notification_id` et `recipients`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `test_test_notification_opens_the_app_home` : `navigate_path == "/"`.
  - `test_test_notification_reaches_phones_that_do_not_receive_alerts` : un téléphone avec `receives_alerts=False` et un abonnement valide reçoit une livraison ; `recipients == 2` avec un second téléphone destinataire.
  - `test_test_notification_skips_invalid_subscriptions`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/notifications -v` ; Expected: FAIL sur les trois.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(notifications): send the test to every subscribed phone`

---

### Task 3: Servir l'app construite et la déployer

**Files:**
- Create: `backend/marmotte/webapp/__init__.py`, `apps.py`, `urls.py`, `views/__init__.py`, `views/app_file.py`, `tests/__init__.py`, `tests/tests_views/test_app_file.py`, `backend/marmotte/settings/project/webapp.py`
- Modify: `backend/marmotte/urls.py`, `backend/marmotte/settings/base.py`, `backend/marmotte/settings/django/apps.py`, `backend/pyproject.toml` (pytest-env : `MARMOTTE_FRONTEND_DIR` vers un dossier de test), `backend/.env.example`, `justfile` (`deploy`)

**Interfaces:**
- Produces :
  - Réglage `FRONTEND_DIR: Path` (`MARMOTTE_FRONTEND_DIR`, défaut `BASE_DIR.parent / "frontend" / "dist"`).
  - `marmotte/urls.py` : après `api/`, `push-test/` et `live-test/`, `re_path(r"^(?!api/|push-test/|live-test/|admin/).*$", app_file)`.
  - `app_file(request: HttpRequest) -> HttpResponse` (GET et HEAD seulement) :
    - un fichier qui existe sous `FRONTEND_DIR` est servi tel quel (`FileResponse`) ;
    - sinon, `index.html` ;
    - un chemin résolu hors de `FRONTEND_DIR` donne 404 ;
    - `index.html` absent : 503 en texte, « L'app n'est pas construite : lancer `npm run build` dans `frontend/` ».
  - En-têtes :
    - `/assets/*` : `Cache-Control: public, max-age=31536000, immutable` ;
    - tout le reste : `Cache-Control: no-cache` ;
    - `.webmanifest` : `application/manifest+json` ;
    - `sw.js` : `text/javascript`.
  - `just deploy` : `cd frontend && npm ci && npm run build` sur le PC, puis `rsync -a --delete --mkpath frontend/dist/ "{{host}}:marmotte/frontend/dist/"`, avant la partie du back.

- [ ] **Step 1: Écrire les tests qui échouent** (`TestAppFile`, dossier de test rempli par une fixture : `index.html`, `assets/app-abc123.js`, `sw.js`, `manifest.webmanifest`)
  - `test_serves_an_existing_file` ;
  - `test_app_route_gives_index` (`/live`, `/setup?step=mic`) ;
  - `test_api_is_never_hidden` (`/api/health` répond en JSON) ;
  - `test_path_outside_the_folder_is_refused` (`/..%2fsecret`) ;
  - `test_assets_are_cached_for_a_year` ;
  - `test_service_worker_and_index_are_not_cached` ;
  - `test_manifest_content_type` ;
  - `test_missing_build_gives_503` ;
  - `test_post_is_refused` (405).
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/webapp -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter** le module, le réglage, l'adresse et la recette.
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(backend): serve the built app and deploy it to the Pi`

---

### Task 4: Client d'API généré

**Files:**
- Create: `frontend/openapi-ts.config.ts`, `frontend/src/api/generated/` (sortie), `frontend/src/api/client.ts`, `frontend/src/api/client.test.ts`, `frontend/src/api/refusals.ts`, `frontend/src/api/refusals.test.ts`, `frontend/.prettierignore`
- Modify: `frontend/package.json`, `frontend/package-lock.json`, `frontend/eslint.config.js`, `.github/workflows/ci.yml` (job `frontend`)

**Interfaces:**
- Consumes: `frontend/openapi.json` (tâche 1).
- Produces :
  - `openapi-ts.config.ts` : `input: "openapi.json"`, `output: "src/api/generated"`. Greffons :
    - `@hey-api/client-fetch` ;
    - `{ name: "@hey-api/typescript", enums: "javascript" }` : les énumérations deviennent des objets, par exemple `RefusalCode.NO_RECIPIENT`, et `typeof RefusalCode[keyof typeof RefusalCode]` en est le type ;
    - `@hey-api/sdk` ;
    - `@tanstack/react-query`.

    Noms générés (vérifiés sur la 0.99.0) :
    - `getState`, `getStateOptions`, `getStateQueryKey` ;
    - `postSiesteMutation`, `postSilentMutation`, `postEndMutation`, `postMicTestMutation`, `postAcceptCameraFailureMutation` ;
    - `patchPhoneMutation` (`path: { phone_id }`), `takePhoneAlertsMutation` ;
    - `getPreferencesOptions`, `getPreferencesQueryKey`, `patchPreferencesMutation` ;
    - `getVapidKeyOptions`, `registerSubscription`, `queueTestNotificationMutation` ;
    - `postOffer`.

    Types : `StateOut`, `PhoneOut`, `ErrorOut`.
  - Script `"api:generate": "openapi-ts"`.
  - `class ApiRefusal extends Error` : `readonly status: number`, `readonly code: string`, `readonly detail: string`.
  - `fetchWithTimeout(timeoutMs: number, baseFetch: typeof fetch = fetch): typeof fetch` : `AbortSignal.any([init.signal, AbortSignal.timeout(timeoutMs)])`.
  - `configureApiClient(apiClient: Client = client): void` :
    - `setConfig({ baseUrl: "", fetch: fetchWithTimeout(REQUEST_TIMEOUT_MS) })` ;
    - un intercepteur d'erreur (`interceptors.error.use`) : un corps `{detail: string, code: string}` avec une réponse devient `ApiRefusal`.
  - `isUnreachable(error: unknown): boolean` : vrai pour un `TypeError` de `fetch` et une `DOMException` `TimeoutError` ou `AbortError`.
  - `refusalText(code: string): string` : un `switch` exhaustif sur les valeurs de `RefusalCode`, dont le `default` reçoit un `never`. Puis `not_found`, puis un texte générique. Textes provisoires (lot 12) :

    | Code | Texte |
    |---|---|
    | `maintenance` | « Le babyphone est en maintenance. » |
    | `mic_not_ok` | « Le micro ne marche pas : la Sieste est impossible. Refais le test du micro. » |
    | `no_recipient` | « Aucun appareil ne reçoit les alertes : choisis-en au moins un. » |
    | `no_valid_recipient` | « Aucun appareil ne peut recevoir les alertes : réactive les notifications sur l'un d'eux. » |
    | `already_running` | « C'est déjà lancé. » |
    | `sieste_running` | « Une Sieste est en cours. » |
    | `not_in_service` | « Rien n'est en cours. » |
    | `last_recipient` | « C'est le dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service. » |
    | `test_running` | « Un test du micro est déjà en cours. » |
    | `detection_unavailable` | « L'écoute du micro ne tourne pas sur le babyphone. » |
    | `detection_starting` | « Le micro démarre, encore quelques secondes. » |
    | `camera_not_failed` | « La caméra n'est pas en panne. » |
    | `live_unavailable` | « Le live est indisponible sur le babyphone. » |
    | `not_found` | « Introuvable : la liste a peut-être changé. » |
    | autre | « Le babyphone a refusé. Réessaie. » |
  - CI, job `frontend`, après `npm ci` : `npm run api:generate`, puis `git diff --exit-code src/api/generated`.

- [ ] **Step 1: Installer et générer** : `npm install --save-exact -D @hey-api/openapi-ts@0.99.0`, `npm install @tanstack/react-query`, puis la configuration et `npm run api:generate`. Expected: `src/api/generated/@tanstack/react-query.gen.ts` contient `getStateOptions`.
- [ ] **Step 2: Écrire les tests qui échouent**
  - `refusals.test.ts` :
    - `gives its own text for every refusal code` : chaque valeur de `RefusalCode` donne un texte non vide, différent du générique ;
    - `gives the generic text for an unknown code`.
  - `client.test.ts` (faux `fetch`) :
    - `aborts a request after the timeout` (délai de 10 ms, `fetch` qui ne répond jamais : `TimeoutError`) ;
    - `turns a 409 body into an ApiRefusal` (`postSieste({ body: {}, throwOnError: true })` avec `{"detail":"x","code":"no_recipient"}` en 409 : `status` 409, `code` `no_recipient`) ;
    - `a 503 body becomes an ApiRefusal too` ;
    - `isUnreachable is true for a network error and a timeout, false for an ApiRefusal`.
- [ ] **Step 3: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/api` ; Expected: FAIL.
- [ ] **Step 4: Implémenter** `client.ts` et `refusals.ts` ; ESLint et Prettier ignorent `src/api/generated` ; étape de la CI.
- [ ] **Step 5: Lancer tous les contrôles du front** — Run: `cd frontend && npm run lint && npm run typecheck && npm run format:check && npx vitest --run && npm run build` ; Expected: tout passe.
- [ ] **Step 6: Commit** (accord de l'auteur) — `feat(frontend): generate the typed API client with hey-api`

---

### Task 5: Squelette de l'app

**Files:**
- Create: `frontend/src/router.tsx`, `frontend/src/routes/__root.tsx`, `_watch.tsx`, `_watch/index.tsx`, `_watch/live.tsx`, `setup.tsx`, `phones.tsx`, `settings.tsx`, `welcome.tsx`, `frontend/src/routeTree.gen.ts` (généré), `frontend/src/components/AppShell.tsx`, `NavBar.tsx` et leurs `.module.css`, `frontend/src/styles/variables.css`, `base.css`, `frontend/src/test/renderApp.tsx`, `frontend/src/test/fakeApi.ts`, `frontend/src/routes/routes.test.tsx`
- Modify: `frontend/src/main.tsx`, `frontend/vite.config.ts`, `frontend/index.html` (`lang="fr"`, titre « Marmotte »), `frontend/package.json`, `.github/workflows/ci.yml`
- Delete: `frontend/src/App.tsx`, `frontend/src/App.test.tsx`

**Interfaces:**
- Consumes: `configureApiClient` (tâche 4).
- Produces :
  - `vite.config.ts` :
    - `tanstackRouter({ target: "react", autoCodeSplitting: true })` avant `react()` ;
    - `server.proxy: { "/api": "http://localhost:8000" }`.
  - `type RouterContext = { queryClient: QueryClient }` ; `createAppRouter(queryClient: QueryClient, history?: RouterHistory)` dans `router.tsx`, avec l'enregistrement du type (`declare module "@tanstack/react-router"`).
  - `main.tsx` :
    - `configureApiClient()` ;
    - un `QueryClient` (`defaultOptions.queries.retry: 1`) ;
    - `QueryClientProvider` et `RouterProvider` ;
    - les outils de débogage de TanStack chargés seulement si `import.meta.env.DEV`.
  - Routes :
    - `/` et `/live` sous la route de mise en page sans chemin `_watch` ;
    - `/setup`, avec `validateSearch` qui rend `{ step: SetupStep }`, où `type SetupStep = "framing" | "mic" | "mode"` (défaut `framing`, valeur inconnue → `framing`) ;
    - `/phones`, `/settings`, `/welcome`.

    Chaque écran a un titre `h1` provisoire : « État », « Live », « Mise en place », « Téléphones », « Réglages », « Bienvenue ».
  - `AppShell` : un en-tête, une zone des bandeaux (vide pour l'instant, slot `banners`), `<Outlet />`. `NavBar` en bas : État `/`, Live `/live`, Téléphones `/phones`, Réglages `/settings`.
  - `styles/variables.css` : couleurs, espacements et tailles de texte en variables CSS. Composants en CSS Modules.
  - Tests :
    - `renderApp(path: string, options?: { queryClient?: QueryClient }): Promise<{ router; queryClient }>`, avec un historique en mémoire ;
    - `fakeApi(routes: Record<string, FakeRoute>): typeof fetch`, où `FakeRoute = { status?: number; body?: unknown } | ((request: Request) => Response | Promise<Response>)` et les clés sont `"POST /api/modes/sieste"`. Une route absente fait échouer le test ;
    - `useFakeApi(routes): void` pose ce `fetch` dans le client généré (`client.setConfig`).
  - CI, après `npm run build` : `git diff --exit-code src/routeTree.gen.ts`.

- [ ] **Step 1: Installer** `@tanstack/react-router`, `@tanstack/react-router-devtools`, `@tanstack/react-query-devtools`, et en développement `@tanstack/router-plugin`.
- [ ] **Step 2: Écrire les tests qui échouent** (`routes.test.tsx`)
  - `each path shows its screen` (les six titres) ;
  - `setup step defaults to framing and ignores an unknown value` (`/setup?step=x` → `framing`) ;
  - `the nav bar links to the four main screens`.
- [ ] **Step 3: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/routes` ; Expected: FAIL.
- [ ] **Step 4: Implémenter** ; lancer `npm run dev` une fois pour produire `routeTree.gen.ts`, puis le versionner.
- [ ] **Step 5: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe ; `npm run dev` affiche l'écran d'état, avec `just web` à côté.
- [ ] **Step 6: Commit** (accord de l'auteur) — `feat(frontend): add the app shell with TanStack Router and Query`

---

### Task 6: PWA : manifeste, service worker, mise à jour

**Files:**
- Create: `frontend/src/sw.ts`, `frontend/tsconfig.sw.json`, `frontend/src/pwa/push.ts`, `push.test.ts`, `frontend/src/pwa/update.ts`, `update.test.ts`, `frontend/public/icons/icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `frontend/public/apple-touch-icon.png`
- Modify: `frontend/vite.config.ts`, `frontend/tsconfig.json` (référence à `tsconfig.sw.json`), `frontend/tsconfig.app.json` (exclut `src/sw.ts`), `frontend/index.html` (`apple-touch-icon`, `theme-color`), `frontend/src/main.tsx`, `frontend/package.json`

**Interfaces:**
- Produces :
  - `VitePWA` avec :
    - `strategies: "injectManifest"`, `srcDir: "src"`, `filename: "sw.ts"` ;
    - `registerType: "prompt"`, `injectRegister: false` ;
    - `injectManifest.globPatterns: ["**/*.{js,css,html,png,svg,webmanifest}"]` ;
    - `devOptions.enabled: false` ;
    - le manifeste : `name` et `short_name` « Marmotte », `lang: "fr"`, `start_url: "/"`, `scope: "/"`, `display: "standalone"`, couleurs des variables CSS, les trois icônes (192, 512, 512 `maskable`).
  - `sw.ts` (lib `WebWorker`, par `tsconfig.sw.json`) :
    - `precacheAndRoute(self.__WB_MANIFEST)` et `cleanupOutdatedCaches()` ;
    - une `NavigationRoute` vers `/index.html`, avec `denylist: [/^\/api\//, /^\/push-test\//, /^\/live-test\//, /^\/admin\//]` ;
    - `message` `{ type: "SKIP_WAITING" }` → `self.skipWaiting()` ;
    - `push` → `showNotification` selon `parsePushPayload` ;
    - `notificationclick` → `close()`, puis `openNotificationTarget`.
  - `push.ts` (sans dépendance au type `ServiceWorkerGlobalScope`) :
    - `parsePushPayload(text: string | null): { title: string; options: NotificationOptions }`. Le format du babyphone est `{"web_push": 8030, "notification": {title, body, lang, navigate, tag}}`, et donne `options = { body, lang, tag, data: { navigate } }`. Un contenu illisible donne `{ title: "Marmotte", options: { data: { navigate: "/" } } }` ;
    - `openNotificationTarget(clients: WindowClientsLike, navigate: string, origin: string): Promise<void>`. Avec une fenêtre de l'app ouverte : `focus()` puis `navigate(url)`. Sinon : `openWindow(url)`. Une adresse d'une autre origine est remplacée par `/`. `WindowClientsLike` est une interface locale minimale.
  - `update.ts` :
    - `registerAppServiceWorker(register = registerSW from "virtual:pwa-register"): void` (`onNeedRefresh` met le drapeau) ;
    - `appUpdate = { isWaiting(): boolean; apply(): Promise<void>; subscribe(listener: () => void): () => void }`, où `apply` appelle la fonction rendue par `registerSW` avec `true` ;
    - le hook `useAppUpdateWaiting(): boolean`.

    `main.tsx` appelle `registerAppServiceWorker()`.

- [ ] **Step 1: Installer** en développement `vite-plugin-pwa`, `workbox-precaching`, `workbox-routing`, `workbox-window`.
- [ ] **Step 2: Écrire les tests qui échouent**
  - `push.test.ts` :
    - `parses the declarative payload of the babyphone` (le JSON ci-dessus, avec `navigate` `https://x.example/live` : titre, `body`, `tag` et `data.navigate` repris) ;
    - `falls back on an unreadable payload` (`null`, `"{"`, un JSON sans `notification`) ;
    - `focuses and navigates an open window` ;
    - `opens a window when none is open` ;
    - `replaces a target on another origin with /`.
  - `update.test.ts` :
    - `is not waiting until the service worker says so` ;
    - `apply reloads with the new service worker`.
- [ ] **Step 3: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/pwa` ; Expected: FAIL.
- [ ] **Step 4: Implémenter.** Les icônes provisoires sont libres (un « M » ou une marmotte stylisée sur fond uni), en PNG versionnés.
- [ ] **Step 5: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe ; `dist/sw.js` et `dist/manifest.webmanifest` existent.
- [ ] **Step 6: Essai à la main** : `npm run build`, puis `just web`, et `http://localhost:8000` dans Chrome. Le service worker est actif (outils de développement, Application). L'app se rouvre après l'arrêt de `just web`. `/api/health` n'est pas servie par le cache.
- [ ] **Step 7: Commit** (accord de l'auteur) — `feat(frontend): make the app installable with a service worker`

---

### Task 7: État en temps réel

**Files:**
- Create: `frontend/src/state/stateStream.ts`, `stateStream.test.ts`, `frontend/src/state/babyphone.ts`, `babyphone.test.ts`, `frontend/src/state/hooks.ts`, `frontend/src/test/fakeEventSource.ts`, `frontend/src/test/stateFixture.ts`
- Modify: `frontend/src/main.tsx`

**Interfaces:**
- Consumes: `getStateQueryKey`, `getStateOptions`, `StateOut` (tâche 4).
- Produces :
  - `type StreamStatus = "connecting" | "live" | "silent"` ;
  - `type StreamSnapshot = { status: StreamStatus; lastMessageAt: number | null; reachedSinceOpening: boolean }` ;
  - `class StateStream` :
    - `constructor(queryClient: QueryClient, deps?: { createEventSource?: (url: string) => EventSourceLike; now?: () => number })` ;
    - méthodes `start(): void`, `stop(): void`, `restartSilenceClock(): void`, `snapshot(): StreamSnapshot`, `subscribe(listener: () => void): () => void` ;
    - adresse `/api/state/events` ;
    - chaque message est lu en JSON et écrit par `queryClient.setQueryData(getStateQueryKey(), state, { updatedAt: now() })` ;
    - le silence se vérifie chaque seconde : rien depuis `SSE_SILENCE_MS`, compté depuis le dernier message ou depuis le dernier `restartSilenceClock`, met `silent`, ferme l'`EventSource` et en ouvre un neuf ;
    - `restartSilenceClock()` remet le compte à zéro, et rouvre la source si elle est fermée.
  - `babyphone.ts` :
    - `isInService(state: StateOut): boolean` ;
    - `remainingSeconds(valueS: number | null, receivedAt: number, now: number): number | null` (arrondi au-dessus, jamais négatif) ;
    - `formatDuration(seconds: number): string` (« 45 s », « 1 min 30 », « 2 min ») ;
    - `modeTitle(state: StateOut, countdownS: number | null, startupS: number | null): string` : « Démarrage… encore 1 min 30 », « Mise en place », « Sieste dans 25 s », « Sieste », « Surveillance silencieuse », « Maintenance » ;
    - `hasValidRecipient(state: StateOut): boolean` (un appareil avec `receives_alerts` et `subscription_valid`) ;
    - `isLastRecipientInService(state: StateOut, phoneId: number): boolean` (en service, l'appareil reçoit les alertes, aucun autre ne les reçoit, comme le back : la validité ne compte pas).
  - `hooks.ts` :
    - `useBabyphoneState(): { state: StateOut | undefined; receivedAt: number; isError: boolean }`, par `useQuery({ ...getStateOptions(), staleTime: Infinity, retry: false })`, avec `receivedAt = dataUpdatedAt` ;
    - `useNow(intervalMs = 1000): number` ;
    - `useStreamSnapshot(): StreamSnapshot` (`useSyncExternalStore`).
  - `main.tsx` : `export const stateStream = new StateStream(queryClient)`, démarré au lancement.
  - Tests : `makeState(overrides?: PartialDeep<StateOut>): StateOut`, un état `setup` complet par défaut ; `FakeEventSource` (`emit(data)`, `fail()`, compteur d'instances).

- [ ] **Step 1: Écrire les tests qui échouent**
  - `stateStream.test.ts` :
    - `writes each message into the cache with its time` ;
    - `is not reached until the first message` ;
    - `a message every 15 s keeps it live` ;
    - `20 s without message makes it silent and opens a new EventSource` (19,9 s : `live`, une instance ; 20 s : `silent`, deux instances) ;
    - `restarting the silence clock gives 20 s again` ;
    - `stop closes the source`.
  - `babyphone.test.ts` :
    - `starting with a service is in service` (`mode` `starting`, `service` `sieste`) ;
    - `setup without service is not in service` ;
    - `countdown is in service` ;
    - `remaining never goes below zero` ;
    - un cas par titre de `modeTitle` ;
    - `formatDuration` ;
    - `hasValidRecipient` (aucun, invalide seul, valide) ;
    - `isLastRecipientInService` (seul destinataire en service → vrai ; hors service → faux ; un autre destinataire à l'abonnement invalide → faux).
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/state` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(frontend): follow the state of the babyphone in real time`

---

### Task 8: Diagnostic, alarme, écran allumé

**Files:**
- Create: `frontend/src/connection/diagnosis.ts`, `diagnosis.test.ts`, `alarm.ts`, `alarm.test.ts`, `webAudioAlarm.ts`, `monitor.ts`, `monitor.test.ts`, `wakeLock.ts`, `wakeLock.test.ts`, `hooks.ts`
- Modify: `frontend/src/main.tsx`

**Interfaces:**
- Consumes: `StateStream`, `StreamSnapshot`, `isInService` (tâche 7).
- Produces :
  - `type Problem = "device-offline" | "babyphone-silent" | "live-broken" | "image-frozen"`.
  - `diagnose(input: { online: boolean; babyphoneSilent: boolean; liveTrouble: "none" | "broken" | "frozen" }): Problem | null`, dans cet ordre : hors ligne, babyphone, live.
  - `problemMessage(problem: Problem): { title: string; detail: string }` :
    - `device-offline` : « Cet appareil n'a plus de réseau. » / « Vérifie son Wi-Fi. » ;
    - `babyphone-silent` : « Le babyphone ne répond pas. » / « Es-tu sur le même Wi-Fi que lui ? Est-il branché ? » ;
    - `live-broken` : « Le live est en panne sur le babyphone, nouvel essai… » / « Les alertes continuent. » ;
    - `image-frozen` : « Image figée, reconnexion… » / « ».

    Avertissement fort après `DURABLE_CUT_MS` de live coupé, flux vivant : « Le live ne revient pas. » / « Les alertes continuent. ». Alarme : « Le babyphone ne répond plus depuis 2 min. »
  - `isDurableCut(troubleSince: number | null, now: number): boolean` : vrai à partir de `DURABLE_CUT_MS`.
  - `AlarmPlayer` : `start(): void`, `stop(): void`, `isUnlocked(): boolean`.
  - `type AlarmInput = { lastContactAt: number | null; reachedSinceOpening: boolean; inServiceAtLastContact: boolean; maintenanceAtLastContact: boolean; visible: boolean; visibleSince: number }`.
  - `class AlarmController`, `constructor(player: AlarmPlayer, now: () => number)` :
    - `update(input: AlarmInput): void` ;
    - `stop(): void` : silence jusqu'à ce que `lastContactAt` change, puis réarmement ;
    - `snapshot(): { ringing: boolean; silenced: boolean; audioUnlocked: boolean }` ;
    - `subscribe(listener: () => void): () => void` ;
    - sonne quand `visible`, `reachedSinceOpening`, `inServiceAtLastContact`, `!maintenanceAtLastContact`, et `now − max(lastContactAt, visibleSince) ≥ DURABLE_CUT_MS`.
  - `WebAudioAlarmPlayer implements AlarmPlayer` :
    - `unlock()` crée ou relance l'`AudioContext`, et pose `navigator.audioSession.type = "playback"` s'il existe ;
    - `start()` : bips de 880 Hz (0,4 s de son, 0,4 s de silence), et `navigator.vibrate?.([400, 200, 400])` répété ;
    - `installAudioUnlock(player: WebAudioAlarmPlayer, target: EventTarget = window): () => void` appelle `unlock()` sur `pointerdown`.
  - `startConnectionMonitor(deps: { stream: StateStream; alarm: AlarmController; queryClient: QueryClient; doc?: Document; now?: () => number }): () => void`. Chaque seconde, il calcule `AlarmInput` : l'état du cache donne le service et le mode au dernier contact, et la visibilité vient de `document`. Sur `visibilitychange` visible, il retient `visibleSince` et appelle `stream.restartSilenceClock()`.
  - `class ScreenWakeLock`, `constructor(nav: Navigator = navigator, doc: Document = document)` : `want(active: boolean): Promise<void>`. Le verrou est redemandé au retour visible tant qu'il est voulu, et rien ne se passe sans `navigator.wakeLock`.
  - `hooks.ts` : `useOnline(): boolean` ; `useAlarm(): AlarmSnapshot & { stop(): void }` ; `useScreenWakeLock(active: boolean): void`.
  - `main.tsx` : l'alarme, le déverrouillage du son et le moniteur sont créés au lancement.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `diagnosis.test.ts` :
    - `offline wins over everything` ;
    - `a silent babyphone wins over the live` ;
    - `a broken live with a live stream is the live` ;
    - `frozen image` ;
    - `nothing wrong gives null` ;
    - `every problem has a message` ;
    - `a cut becomes durable at 120 s`.
  - `alarm.test.ts` (faux lecteur, horloge simulée) :
    - `never rings without a contact since opening` ;
    - `never rings out of service` ;
    - `never rings in maintenance` ;
    - `rings in silent surveillance` ;
    - `rings at 120 s, not at 119 s` ;
    - `stop silences until the next contact, then rearms` ;
    - `hidden time does not count for the alarm` (dernier contact il y a 8 h, `visibleSince` maintenant : rien ; 120 s plus tard : sonne) ;
    - `reports whether the sound is unlocked`.
  - `monitor.test.ts` :
    - `coming back visible restarts the silence clock` ;
    - `feeds the service and mode of the last state to the alarm`.
  - `wakeLock.test.ts` :
    - `asks for the lock when wanted and releases it` ;
    - `asks again when the page comes back visible` ;
    - `does nothing without the API`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/connection` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(frontend): diagnose cuts, ring the alarm and keep the screen on`

---

### Task 9: Session du live

**Files:**
- Create: `frontend/src/live/session.ts`, `session.test.ts`, `frontend/src/live/progress.ts`, `progress.test.ts`, `frontend/src/test/fakeWebRtc.ts`

**Interfaces:**
- Consumes: `postOffer`, `fetchWithTimeout`, `OFFER_TIMEOUT_MS` (tâche 4).
- Produces :
  - `type LiveStatus = "idle" | "connecting" | "playing" | "audio-only" | "retrying" | "closed"` ;
  - `type LiveSnapshot = { status: LiveStatus; stream: MediaStream | null; trouble: "none" | "broken" | "frozen"; troubleSince: number | null }` ;
  - `type LiveDeps = { createPeerConnection: (config: RTCConfiguration) => RTCPeerConnection; postOffer: (sdp: string) => Promise<{ sdp: string; video: boolean }>; readCounter?: (pc: RTCPeerConnection, kind: "video" | "audio") => Promise<number>; now?: () => number }` ;
  - `defaultLiveDeps(): LiveDeps` : `postOffer` du client généré, avec `fetch: fetchWithTimeout(OFFER_TIMEOUT_MS)` ;
  - `class LiveSession` :
    - `constructor(deps: LiveDeps)` ;
    - méthodes `open(): void`, `close(): void`, `cameraIsBack(): void`, `snapshot(): LiveSnapshot`, `subscribe(listener: () => void): () => void` ;
    - déroulé d'un essai :
      1. connexion neuve (`iceServers: []`), deux transceivers `recvonly`, offre ;
      2. collecte ICE attendue `ICE_GATHERING_MAX_MS` au plus ;
      3. `postOffer` avec `pc.localDescription.sdp` ;
      4. `video` retenu avant `setRemoteDescription` ;
      5. premier `video: false` : fermeture, attente de `NO_VIDEO_RETRY_DELAY_MS`, essai neuf, une seule fois ;
      6. second `video: false` : `audio-only`, et `stream` ne porte que les pistes son ;
    - échec (offre refusée ou injoignable, `connectionState` `failed`, image figée) : `retrying` avec `trouble`, nouvel essai aussitôt, puis toutes les `LIVE_RETRY_MS` ;
    - `close()` arrête les pistes, ferme la connexion et annule toute attente ;
    - `cameraIsBack()` en `audio-only` rouvre une session neuve ;
  - `progress.ts` :
    - `readReceivedCounter(pc: RTCPeerConnection, kind: "video" | "audio"): Promise<number>` : `framesDecoded` du `inbound-rtp` vidéo, ou `bytesReceived` du son ;
    - `class ProgressWatch` : `constructor(read: () => Promise<number>, onFrozen: () => void, now?: () => number)`, `start(): void`, `stop(): void`. Une lecture par seconde ; un compteur inchangé pendant `FROZEN_MS` appelle `onFrozen` une fois.
  - `fakeWebRtc.ts` : `FakePeerConnection`, qui enregistre les offres, déclenche `ontrack` dans `setRemoteDescription` et expose `connectionState` à la main ; `fakeTrack(kind)`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `session.test.ts` :
    - `plays with video at the first answer` ;
    - `no video then video uses a new connection and a new offer after 1.5 s` (deux connexions, deux offres différentes, rien avant 1,5 s) ;
    - `two answers without video give audio only with the audio tracks alone` ;
    - `never posts the same offer twice` (sur cinq essais ratés) ;
    - `an unreachable relay is retried at once, then every 5 s` ;
    - `a failed connection is replaced by a new one` ;
    - `a frozen image gives frozen and a new connection` ;
    - `close stops the tracks, closes the connection and cancels the retry` ;
    - `camera back while audio only reopens with video`.
  - `progress.test.ts` :
    - `growing counter is not frozen` ;
    - `counter unchanged for 3 s calls onFrozen once`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/live` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(frontend): open the live with the retry rules of the relay`

---

### Task 10: Écran du live

**Files:**
- Create: `frontend/src/live/sound.ts`, `sound.test.ts`, `frontend/src/live/useLiveSession.ts`, `frontend/src/components/LiveView.tsx`, `LiveView.test.tsx`, `SoundButton.tsx`, `DayNightToggle.tsx`, `ProblemBanner.tsx`, `useMediaQuery.ts` (et leurs `.module.css`)
- Modify: `frontend/src/routes/_watch.tsx`, `_watch/live.tsx`, `_watch/index.tsx`, `frontend/src/routes/routes.test.tsx`

**Interfaces:**
- Consumes: `LiveSession`, `defaultLiveDeps` (tâche 9) ; `diagnose`, `problemMessage`, `isDurableCut`, `useOnline`, `useScreenWakeLock` (tâche 8) ; `useBabyphoneState`, `useStreamSnapshot`, `isInService`, `modeTitle` (tâche 7) ; `patchPreferencesMutation` (tâche 4).
- Produces :
  - `type SoundState = "on" | "muted" | "kept-muted"` ;
  - `nextSoundState(state: SoundState): SoundState` (`on` → `muted` → `kept-muted` → `on`) ;
  - `loadSoundState(storage: Storage): SoundState` (`kept-muted` si `marmotte.soundKeptMuted` vaut `"1"`, sinon `on`) ;
  - `saveSoundState(storage: Storage, state: SoundState): void` (ne garde que `kept-muted`) ;
  - `useLiveSession(active: boolean): LiveSession` : une session ouverte tant que `active` et la page visible, fermée sinon (`visibilitychange` compris) ; `cameraIsBack()` quand `camera.status` repasse `ok` ;
  - `LiveView` (`{ session: LiveSession }`) :
    - `<video playsInline autoPlay>` avec le `stream` ;
    - `muted` selon le son ; un `play()` refusé (`NotAllowedError`) donne muet et le bouton « Toucher pour le son » ;
    - la classe de nuit (`grayscale(1)`) quand `camera.day_night` vaut `night` ;
    - par-dessus l'image : le titre du mode, `ProblemBanner`, « Caméra indisponible, son seul » en `audio-only`, `SoundButton` et `DayNightToggle` ;
    - `useScreenWakeLock` actif tant que la vue est montée et la session ouverte ;
  - `DayNightToggle` : « Jour » / « Nuit », par `patchPreferencesMutation` (`day_night`) ;
  - `useMediaQuery(query: string): boolean` et `WIDE_QUERY` ;
  - route `_watch` :
    - `wide = useMediaQuery(WIDE_QUERY)` ;
    - le live tourne sur `/live` ; en grand écran sur `/` quand le babyphone est en service ou après « Voir le live » ;
    - grand écran : le volet du live et l'écran de la route côte à côte ;
    - sur `/live` en téléphone : le live seul, plein écran en paysage.
  - `ProblemBanner` (`{ liveTrouble, troubleSince }`) : le message de `diagnose`, et l'avertissement fort quand `isDurableCut`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `sound.test.ts` :
    - `cycles on, muted, kept muted, on` ;
    - `only kept muted is stored` ;
    - `starts kept muted when stored`.
  - `LiveView.test.tsx` (fausse session, `HTMLMediaElement.prototype.play` remplacé) :
    - `starts with sound when the browser lets it` ;
    - `starts muted with a touch for sound prompt when play is refused` ;
    - `touch for sound unmutes` ;
    - `kept muted starts muted without the prompt` ;
    - `night shows the image in grey` ;
    - `audio only shows the message` ;
    - `a live cut for 2 min shows the strong warning`.
  - `routes.test.tsx` (`matchMedia` simulé) :
    - `wide screen shows the state and the live side by side` ;
    - `narrow / runs no live` ;
    - `wide / runs the live in service and offers it otherwise` ;
    - `leaving to /phones closes the live` ;
    - `hiding the app closes the live and showing it reopens`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/live src/components src/routes` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Essai à la main** : `just go2rtc`, `just web` et `npm run dev`. Le live s'ouvre sur `/live`, la mire est grise la nuit et le bip s'entend. Après `simulate camera failed`, le son reste seul, avec le message. `just go2rtc` arrêté donne le bandeau du live en panne.
- [ ] **Step 6: Commit** (accord de l'auteur) — `feat(frontend): add the live screen with sound and day or night`

---

### Task 11: Zoom au doigt

**Files:**
- Create: `frontend/src/live/zoom.ts`, `zoom.test.ts`, `frontend/src/live/usePinchZoom.ts`
- Modify: `frontend/src/components/LiveView.tsx`, `LiveView.test.tsx`

**Interfaces:**
- Produces :
  - `type ZoomState = { scale: number; x: number; y: number }` ; `NO_ZOOM: ZoomState = { scale: 1, x: 0, y: 0 }` ; `MIN_SCALE = 1`, `MAX_SCALE = 4` ;
  - `pinchZoom(start: ZoomState, startDistance: number, distance: number, center: Point, box: Size): ZoomState` : échelle bornée, et le point sous les doigts reste en place ;
  - `panZoom(state: ZoomState, dx: number, dy: number, box: Size): ZoomState` : l'image agrandie couvre toujours la zone ;
  - `usePinchZoom(ref: RefObject<HTMLElement | null>): { style: CSSProperties; reset(): void }` : événements de pointeur, un double toucher en moins de 300 ms revient à `NO_ZOOM`. La zone a `touch-action: none`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `zoom.test.ts` :
    - `scale stays between 1 and 4` ;
    - `the point under the fingers stays in place` ;
    - `panning stops at the edges` ;
    - `no panning at scale 1`.
  - `LiveView.test.tsx` : `double tap resets the zoom`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/live/zoom.test.ts src/components/LiveView.test.tsx` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(frontend): zoom the live with two fingers`

---

### Task 12: Appareil : premier lancement et notifications

**Files:**
- Create: `frontend/src/device/identity.ts`, `identity.test.ts`, `platform.ts`, `platform.test.ts`, `install.ts`, `notifications.ts`, `notifications.test.ts`, `frontend/src/components/WelcomeFlow.tsx`, `WelcomeFlow.test.tsx`, `NotificationsPanel.tsx`, `NotificationsReminder.tsx`
- Modify: `frontend/src/routes/welcome.tsx`, `frontend/src/main.tsx` (`captureInstallPrompt()`)

**Interfaces:**
- Consumes: `getVapidKeyOptions`, `registerSubscription`, `queueTestNotificationMutation`, `ApiRefusal`, `isUnreachable` (tâche 4).
- Produces :
  - `identity.ts` (`Storage` injecté) :
    - `getPhoneId(storage: Storage): number | null`, `setPhoneId(storage: Storage, id: number): void` ;
    - `getDeviceName(storage: Storage): string | null`, `setDeviceName(storage: Storage, name: string): void` ;
    - `isWelcomeDone(storage: Storage): boolean`, `setWelcomeDone(storage: Storage): void`.
  - `platform.ts` :
    - `type Platform = { kind: "iphone" | "ipad" | "android" | "desktop"; installed: boolean; iosNotInstalled: boolean }` ;
    - `detectPlatform(nav: Navigator, matchMedia: (q: string) => MediaQueryList): Platform`. iPad : `Macintosh` dans l'identifiant et `maxTouchPoints > 1`. Installée : `display-mode: standalone`, ou `navigator.standalone` ;
    - `defaultDeviceName(kind): string` : « iPhone », « iPad », « Android », « PC ».
  - `install.ts` : `captureInstallPrompt(target: Window = window): void`, `canPromptInstall(): boolean`, `promptInstall(): Promise<boolean>`.
  - `notifications.ts` :
    - `type PushSupport = "supported" | "needs-install" | "unsupported"` ; `pushSupport(platform: Platform, env?: PushEnv): PushSupport` ;
    - `urlBase64ToUint8Array(value: string): Uint8Array<ArrayBuffer>` ;
    - `enableNotifications(name: string, env?: PushEnv): Promise<EnableResult>`. Elle demande l'autorisation (dans le geste), puis `serviceWorker.ready`, la clé VAPID (`public_key`), `pushManager.subscribe({ userVisibleOnly: true, applicationServerKey })`, `registerSubscription({ body: { name, endpoint, keys: { p256dh, auth } } })`, et enfin `setPhoneId` ;
    - `type EnableResult = { ok: true; phoneId: number } | { ok: false; reason: "denied" | "unsupported" | "refused-by-babyphone" | "unreachable" }` ;
    - `resendSubscription(name: string, env?: PushEnv): Promise<void>` : silencieuse, seulement si l'autorisation est `granted` ; abonnement courant, ou neuf s'il manque ; aucune erreur ne remonte.
  - `WelcomeFlow` :
    - étapes `install` (sautée si l'app est installée), `name`, `notifications` ;
    - les textes du design : guide Safari, « Installer », « Continuer sans installer », et sur iPhone « sans installation, les notifications ne marcheront pas » ;
    - nom prérempli, 40 caractères au plus ;
    - « Activer », le conseil pour « Ne pas déranger » et « Concentration », « Envoyer un test », « Plus tard » ;
    - prop `onDone(): void` ; la fin appelle `setWelcomeDone`.
  - `NotificationsPanel` : état, « Activer », « Envoyer un test », et un message par `reason`. `refused-by-babyphone` donne « Ce navigateur ne peut pas recevoir les notifications de Marmotte ; utilise Chrome, Firefox ou Safari. »
  - `NotificationsReminder` : un lien discret vers `/settings`, affiché sans `phoneId` ou sans autorisation.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `identity.test.ts` : `stores and reads each key`.
  - `platform.test.ts` :
    - `iPhone in Safari not installed` ;
    - `iPad says Macintosh but is touch` ;
    - `Mac without touch is a desktop` ;
    - `Android` ;
    - `installed by display mode` ;
    - `default names`.
  - `notifications.test.ts` (faux `Notification`, `pushManager`, `fetch`) :
    - `enables: asks, subscribes with the key, sends name, endpoint and keys, stores the phone id` ;
    - `denied sends nothing` ;
    - `a 422 is refused by the babyphone` ;
    - `an unreachable babyphone` ;
    - `resend posts the current subscription silently` ;
    - `resend does nothing without permission` ;
    - `urlBase64ToUint8Array`.
  - `WelcomeFlow.test.tsx` :
    - `iPhone not installed shows the Safari guide and lets go on` ;
    - `installed skips the install step` ;
    - `name is prefilled and limited to 40` ;
    - `later finishes without subscribing`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/device src/components/WelcomeFlow.test.tsx` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(frontend): add the first launch and the notifications of a device`

---

### Task 13: Test du micro et mise en place

**Files:**
- Create: `frontend/src/components/micLevel.ts`, `micLevel.test.ts`, `MicTest.tsx`, `MicTest.test.tsx`, `SetupFlow.tsx`, `SetupFlow.test.tsx`, `frontend/src/state/ownActions.ts`, `ownActions.test.ts`
- Modify: `frontend/src/routes/setup.tsx`

**Interfaces:**
- Consumes: `postMicTestMutation`, `postSiesteMutation`, `postSilentMutation`, `getPreferencesOptions`, `refusalText`, `ApiRefusal` (tâche 4) ; `useBabyphoneState`, `isInService` (tâche 7) ; `LiveView`, `useLiveSession`, `DayNightToggle` (tâche 10).
- Produces :
  - `levelPercent(levelDb: number | null): number` : −60 dB → 0, 0 dB → 100, borné ; `null` → 0.
  - `MicTest` (`{ onResult?: (passed: boolean) => void }`) :
    - « Fais du bruit pendant 5 s (parle, tape dans tes mains) », puis « Lancer le test » ;
    - pendant le test (`mic_test.state` `running`) : la jauge et le décompte ;
    - `passed` : « Le micro t'a entendu » ; `failed` : « Le micro n'a rien entendu » ; puis « Refaire » ;
    - `detection_starting` : le texte, et un nouvel essai seul après `MIC_TEST_RETRY_MS = 3_000` ;
    - `test_running` : suit le test en cours ;
    - `detection_unavailable` : le texte.
  - `ownActions.ts` : `noteOwnModeAction(now: number): void`, `isOwnModeChange(now: number): boolean` (vrai dans les `OWN_ACTION_MS = 5_000` qui suivent).
  - `SetupFlow` (`{ step: SetupStep }`) :
    - `framing` : `LiveView` et `DayNightToggle`, « Suivant », « Passer » ;
    - `mic` : `MicTest`, « Suivant » ;
    - `mode` : la durée du compte à rebours (préremplie par `countdown_s`, de 5 à 300 s), « Lancer la Sieste » (`postSieste({ body: { countdown_s } })`) et « Lancer la Surveillance » (`postSilent`). Chaque bouton est grisé, avec `refusalText` du premier motif de `sieste_blocked_by` ou `silent_blocked_by`. Un lien mène vers `/phones` pour `no_recipient`, et vers `?step=mic` pour `mic_not_ok`. Un succès appelle `noteOwnModeAction`, puis va sur `/live`.
  - Route `/setup` : `beforeLoad` renvoie vers `/` si l'état en cache dit « en service ».

- [ ] **Step 1: Écrire les tests qui échouent**
  - `micLevel.test.ts` : `maps -60..0 dB to 0..100 and clamps`.
  - `ownActions.test.ts` : `own for 5 s, then not`.
  - `MicTest.test.tsx` :
    - `shows the gauge and the countdown while running` ;
    - `passed and failed texts` ;
    - `retries alone while the detection starts` ;
    - `follows a test already running`.
  - `SetupFlow.test.tsx` :
    - `framing, mic, then mode` ;
    - `skip goes to the mode` ;
    - `countdown is prefilled and bounded` ;
    - `launching the sieste sends the countdown and opens the live` ;
    - `a refused mode is greyed with its reason and link` ;
    - `setup in service goes back to the state`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/components src/state/ownActions.test.ts` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(frontend): add the setup with the microphone test`

---

### Task 14: État et ouverture

**Files:**
- Create: `frontend/src/state/opening.ts`, `opening.test.ts`, `frontend/src/state/modeChange.ts`, `modeChange.test.ts`, `frontend/src/components/StatusScreen.tsx`, `StatusScreen.test.tsx`, `Banners.tsx`, `Banners.test.tsx`, `ConfirmDialog.tsx`
- Modify: `frontend/src/routes/_watch/index.tsx`, `frontend/src/routes/__root.tsx` (bandeaux), `frontend/src/main.tsx`, `frontend/src/components/WelcomeFlow.tsx` (la fin passe par l'ouverture)

**Interfaces:**
- Consumes: `appUpdate` (tâche 6) ; `StateStream`, `useBabyphoneState`, `useNow`, `useStreamSnapshot`, `modeTitle`, `hasValidRecipient`, `isInService` (tâche 7) ; `useAlarm`, `useOnline`, `diagnose` (tâche 8) ; `MicTest`, `noteOwnModeAction`, `isOwnModeChange` (tâche 13) ; `isWelcomeDone`, `getDeviceName`, `resendSubscription`, `NotificationsReminder` (tâche 12) ; `postEndMutation`, `postSiesteMutation`, `postSilentMutation`, `postAcceptCameraFailureMutation` (tâche 4).
- Produces :
  - `openingTarget(input: { path: string; welcomeDone: boolean; state: StateOut | null }): "/welcome" | "/live" | null` :
    - `/live` → `null` ;
    - premier lancement pas fini → `/welcome` (`null` si on y est déjà) ;
    - en service → `/live` ;
    - sinon `null`.
  - `class OpeningController` :
    - `constructor(deps: { router; queryClient; appUpdate; resend: () => Promise<void>; storage: Storage; now?: () => number })` ;
    - `open(): Promise<void>` : une mise à jour qui attend s'installe d'abord (rechargement, fin) ; sinon `resend()` part sans attendre, l'état est lu par `queryClient.fetchQuery(getStateOptions())` en `REQUEST_TIMEOUT_MS` au plus (une erreur vaut `null`), puis `router.navigate({ to })` si `openingTarget` le demande ;
    - `onVisibilityChange(visible: boolean): void` : un retour visible après plus de `REOPEN_AFTER_MS` caché rappelle `open()` ;
    - `main.tsx` appelle `open()` au lancement et branche `visibilitychange` ; la fin de `WelcomeFlow` appelle `open()`.
  - `modeChangeText(previous: StateOut, next: StateOut): string | null`, d'après `service` :
    - `none` → `sieste` : « Sieste lancée » ;
    - `none` → `silent` : « Surveillance lancée » ;
    - `sieste` → `none` : « Sieste terminée » ;
    - `silent` → `none` : « Surveillance terminée » ;
    - `silent` → `sieste` : « Sieste lancée » ;
    - `sieste` → `silent` : « Surveillance lancée » ;
    - sinon `null`.
  - `Banners`, dans `AppShell` sur tous les écrans :
    - le problème de connexion et l'avertissement fort ;
    - l'alarme : « Arrêter l'alarme », et « Touche l'écran une fois pour que l'alarme puisse sonner » si le son n'est pas déverrouillé ;
    - le changement de mode venu d'ailleurs (`!isOwnModeChange`) ;
    - « Nouvelle version : toucher pour recharger » (`appUpdate.apply()`) ;
    - `NotificationsReminder`.
  - `StatusScreen` :
    - le titre du mode en grand, avec les décomptes de `useNow` ;
    - les indicateurs : micro, caméra (`ok`, en panne, en veille, inconnue), réseau ;
    - le micro en panne : « Les alertes ne peuvent pas partir », et « Refaire le test », qui ouvre `MicTest` sur place ;
    - la caméra en panne non acceptée : un avertissement et « J'ai compris » (`postAcceptCameraFailure`) ; une panne acceptée devient un petit indicateur ;
    - sans destinataire valide : « Aucun téléphone ne recevra les alertes », avec un lien vers `/phones` ;
    - les actions du design ;
    - « Terminer » ouvre `ConfirmDialog` : « Terminer la sieste ? Plus aucune alerte ne partira. », ou « Terminer la surveillance ? » ;
    - un succès note l'action et mène à `/` ;
    - une action refusée est grisée, avec sa raison ;
    - flux `silent` : l'état grisé et « Dernière nouvelle il y a 45 s ».

- [ ] **Step 1: Écrire les tests qui échouent**
  - `opening.test.ts` :
    - `openingTarget` en table ;
    - `opening never leaves /live` ;
    - `launch in service goes to the live` ;
    - `launch while restarting a sieste goes to the live` ;
    - `launch out of service stays on the state` ;
    - `no answer within 8 s stays on the state with the message` ;
    - `first launch goes to welcome` ;
    - `a waiting update is applied before anything else` ;
    - `coming back after 61 s opens again, after 59 s does not` ;
    - `going back to / inside the app does not open the live` ;
    - `the subscription is resent at each opening`.
  - `modeChange.test.ts` : la table.
  - `Banners.test.tsx` :
    - `a change made elsewhere shows a banner and keeps the screen` ;
    - `an own change shows no banner` ;
    - `the alarm can be stopped` ;
    - `the update banner reloads`.
  - `StatusScreen.test.tsx` :
    - `shows each mode with its countdown` ;
    - `mic failed offers the test again` ;
    - `camera failed can be accepted and becomes an indicator` ;
    - `standby is not a failure` ;
    - `no valid recipient shows the big alert` ;
    - `terminate asks first and stays on the state` ;
    - `refused actions are greyed with their reason` ;
    - `a silent babyphone greys the state with its age`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/state src/components` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Essai à la main** (simulation du lot 4 et `just go2rtc`) :
  - démarrage, mise en place, puis Sieste et live ;
  - deux onglets : « Terminer » dans l'un, bandeau dans l'autre ;
  - `simulate camera failed` puis « J'ai compris » ;
  - `just web` arrêté : le message en 20 s, puis l'alarme à 2 min.
- [ ] **Step 6: Commit** (accord de l'auteur) — `feat(frontend): add the state screen and the opening rules`

---

### Task 15: Téléphones et réglages

**Files:**
- Create: `frontend/src/components/PhonesScreen.tsx`, `PhonesScreen.test.tsx`, `SettingsScreen.tsx`, `SettingsScreen.test.tsx`
- Modify: `frontend/src/routes/phones.tsx`, `settings.tsx`

**Interfaces:**
- Consumes: `patchPhoneMutation`, `takePhoneAlertsMutation`, `getPreferencesOptions`, `getPreferencesQueryKey`, `patchPreferencesMutation`, `refusalText` (tâche 4) ; `useBabyphoneState`, `isLastRecipientInService` (tâche 7) ; `getPhoneId`, `getDeviceName`, `setDeviceName`, `resendSubscription`, `NotificationsPanel` (tâche 12).
- Produces :
  - `PhonesScreen` :
    - une ligne par appareil de `state.recipients`, avec « (cet appareil) » pour celui dont l'`id` vaut `getPhoneId` ;
    - l'interrupteur « Reçoit les alertes » (`patchPhone({ path: { phone_id }, body: { receives_alerts } })`), grisé si `isLastRecipientInService`, avec « Dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service » ;
    - un abonnement invalide : le badge « Ne reçoit plus les alertes » et « Ouvre Marmotte sur cet appareil pour les réactiver » ;
    - « Je prends les alertes » (`takePhoneAlerts` avec son `id`), grisé sans `phoneId`, avec « Active les notifications de cet appareil pour recevoir les alertes » et un lien vers `/settings` ;
    - « Tous les appareils » : un `patchPhone` à `true` pour chaque appareil valide qui ne reçoit pas les alertes ;
    - un refus donne son texte.
  - `SettingsScreen` :
    - les réglages : sensibilité (« Basse », « Moyenne », « Haute »), pause anti-rafale (30 à 600 s), compte à rebours (5 à 300 s), caméra à la demande ;
    - chaque changement passe par `patchPreferences`, et le succès invalide `getPreferencesQueryKey()` ;
    - le nom de cet appareil : l'enregistrement appelle `setDeviceName` et `resendSubscription` ;
    - `NotificationsPanel` ;
    - « Version » `state.version`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `PhonesScreen.test.tsx` :
    - `marks this device` ;
    - `toggles a recipient` ;
    - `the last recipient in service is greyed with the reason` ;
    - `an invalid subscription shows the badge` ;
    - `take the alerts uses this device` ;
    - `take the alerts is greyed without notifications` ;
    - `all devices sets every valid one` ;
    - `a refusal shows its text`.
  - `SettingsScreen.test.tsx` :
    - `shows the settings of the babyphone` ;
    - `a change patches and reloads the settings` ;
    - `values out of bounds are refused before sending` ;
    - `renaming resends the subscription` ;
    - `shows the version`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd frontend && npx vitest --run src/components/PhonesScreen.test.tsx src/components/SettingsScreen.test.tsx` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer tous les contrôles du front** (commande de la tâche 4) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(frontend): add the phones and settings screens`

---

### Task 16: Parcours Playwright et CI

**Files:**
- Create: `frontend/playwright.config.ts`, `frontend/e2e/fakeBabyphone.ts`, `frontend/e2e/welcome.spec.ts`, `setup.spec.ts`, `opening.spec.ts`, `cuts.spec.ts`, `layout.spec.ts`
- Modify: `frontend/package.json` (`"e2e": "playwright test"`), `frontend/eslint.config.js`, `.github/workflows/ci.yml` (job `frontend`), `frontend/.gitignore` (`test-results/`, `playwright-report/`)

**Interfaces:**
- Consumes: l'app construite (`npm run build`).
- Produces :
  - `playwright.config.ts` :
    - `webServer: { command: "npm run preview -- --port 4173 --strictPort", port: 4173 }` ;
    - `use.serviceWorkers: "block"` (sinon le service worker passerait à côté des interceptions) ;
    - projets `iphone` (`devices["iPhone 15"]`), `ipad` (`devices["iPad Pro 11 landscape"]`), `desktop` (`devices["Desktop Chrome"]`).
  - `fakeBabyphone.ts` :
    - `installFakeBabyphone(page: Page, scenario: { state: StateOut; silent?: boolean }): Promise<FakeBabyphone>`. Il passe par `page.route("**/api/**")`. Le flux est servi en `text/event-stream`, un message puis la fin, avec `retry: 1000`. `silent: true` ne répond plus ;
    - `FakeBabyphone` : `setState(state)`, `requests(): string[]` ;
    - une `RTCPeerConnection` simulée par `page.addInitScript` : piste d'une toile animée, réponse `video: true` ;
    - le repère du premier lancement posé, sauf dans `welcome.spec.ts`.
  - CI, après `npm run build` :
    - `npx playwright install --with-deps chromium webkit`, les navigateurs gardés en cache (`~/.cache/ms-playwright`, clé = version de Playwright) ;
    - puis `npm run e2e`.

- [ ] **Step 1: Écrire les parcours**
  - `welcome.spec.ts` : `iPhone not installed: guide, name, later, then the state`.
  - `setup.spec.ts` : `setup to the sieste opens the live` (les requêtes contiennent `POST /api/modes/sieste` avec `countdown_s`).
  - `opening.spec.ts` :
    - `in service the app opens on the live` ;
    - `an alert path opens the live`.
  - `cuts.spec.ts` :
    - `offline device shows its message` (`context.setOffline(true)`) ;
    - `a silent babyphone is shown within 30 s` (`page.clock`) ;
    - `opened far from home shows the message without black screen`.
  - `layout.spec.ts` (iPad) : `state and live side by side`.
- [ ] **Step 2: Lancer** — Run: `cd frontend && npm run build && npx playwright install chromium webkit && npm run e2e` ; Expected: tout passe sur les trois projets.
- [ ] **Step 3: CI et durée** : la CI passe ; le job `frontend` reste sous 8 min, et la CI complète sous 15 min.
- [ ] **Step 4: Commit** (accord de l'auteur) — `test(frontend): run the main journeys with Playwright in CI`

---

### Task 17: Documentation

**Files:**
- Create: `docs/features/app.md` (skill `write-doc`), `docs/runbooks/tester-l-app.md`
- Modify (mentions datées « Amendé le … » là où une exigence change) :
  - `docs/features/notifications.md`, `docs/features/live.md` ;
  - `docs/fonctionnel/specs-fonctionnelles.md` : § 2 et NF-07 (tablette, PC), F-07 (« Plus tard »), F-25 (son après un toucher sur iPhone, d'après l'essai), F-30 et F-43 (coupure, alarme), F-33 (« Tous les appareils ») ;
  - `docs/technique/choix-techniques-et-architecture.md`, § 9.2 et § 13 ;
  - `docs/plans/2026-11-19-plan-directeur-v1.md` : § 3, § 4 (F-43 au lot 6), essai Android au dernier lot ;
  - `docs/plans/resultats-tests-prealables.md` : ligne « Live sur un Android ; niveau du son », mention datée ;
  - `CLAUDE.md`, `frontend/README.md`, `backend/.env.example` ;
  - et en local, non versionnés : `docs/brainstorming/notes-brainstorming.md` (D112 à D120, recopiées du design), `docs/backlog.md` (relecture).

- [ ] **Step 1: Écrire `app.md`** :
  - écrans et règles d'ouverture ;
  - « en service » ;
  - flux et silence ;
  - live et nouvel essai ;
  - diagnostic et alarme ;
  - service worker et mise à jour ;
  - identité de l'appareil ;
  - client généré et `just api` ;
  - tests et Playwright ;
  - limites connues : alarme et iPhone, `navigator.onLine`, Edge et Brave, deux abonnements avec `/push-test/`, API sans protection avant le lot 8.
- [ ] **Step 2: Écrire le runbook**, avec les étapes 1 à 10 du livrable du design, la commande et le résultat attendu pour chacune. Il comprend :
  - comment provoquer une alerte (détection `--alsa micro` et un pleur joué, ou `--wav`) ;
  - la mesure du son par `volumedetect`.
- [ ] **Step 3: Mettre à jour** les autres fichiers. Dans `CLAUDE.md` :
  - commandes `just api`, `npm run api:generate`, `npm run e2e` ;
  - organisation de `frontend/src/` ;
  - règle des liens vers la doc dans les commentaires ;
  - `MARMOTTE_FRONTEND_DIR` ;
  - un piège : une montée de version du back change `frontend/openapi.json` (lancer `just api`).
- [ ] **Step 4: Vérifier** — Run: `just lint` ; `grep -r -i -E "codé par|par claude|sous-agent|subagent|agentic|sonnet|claude opus" docs CLAUDE.md frontend/README.md` ; Expected: tout passe, aucune mention.
- [ ] **Step 5: Commit** (accord de l'auteur) — `docs: document the app and its test on the devices`

---

### Task 18: Livrable sur le vrai matériel (avec l'auteur)

- [ ] **Step 1: Préparer.** Lancer `just deploy`. Sur le Pi, le web tourne en HTTPS sur le port 8443 (installation du lot 3), avec la détection sur le micro, le service des notifications et go2rtc.
- [ ] **Step 2: Parcours** (runbook ; l'auteur coche chaque point) :
  1. installation depuis Safari sur l'iPhone ;
  2. premier lancement ;
  3. notification de test ;
  4. mise en place jusqu'à la Sieste ;
  5. **alerte sur l'iPhone verrouillé, touchée : le live s'ouvre**, et noter si le son vient seul ;
  6. iPad Pro côte à côte, écran allumé 10 min, zoom ;
  7. Chrome sur le PC : notification et clic ;
  8. coupures : Wi-Fi de l'appareil, câble du Pi (message en moins de 30 s, alarme à 2 min), go2rtc arrêté ;
  9. iPhone en 4G ;
  10. les trois états du son, et l'alarme avec le bouton silencieux ;
  11. le niveau du son du live.
- [ ] **Step 3: Noter les résultats** dans `docs/plans/resultats-tests-prealables.md` (section « Lot 6 »). Ajuster si besoin les valeurs de temps (commit à part, accord de l'auteur). Amender F-25 d'après l'essai. Reporter au backlog ce qui sort du lot.
- [ ] **Step 4: Relire le backlog** (entrées 13 et 26), puis créer la PR (skills `pre-push` et `pr-create`, `Closes #8`).
