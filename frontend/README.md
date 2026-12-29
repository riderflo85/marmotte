# Marmotte : le front

L'app des parents, installée sur l'écran d'accueil des téléphones (PWA) : React 19, TypeScript 6, Vite 8, TanStack Router et Query, client d'API généré par hey-api. Elle montre l'état du babyphone en temps réel (pannes, température et humidité comprises, avec le redémarrage quand il peut réparer), ouvre le live (image, son, zoom au doigt, Jour / Nuit), guide la mise en place, gère les destinataires des alertes et les réglages, reçoit les notifications et, sans nouvelles du babyphone pendant 2 minutes, sonne elle-même. `marmotte-web` la sert à la même adresse que l'API.

Fonctionnement détaillé : [`docs/features/app.md`](../docs/features/app.md). Essai sur le PC et sur les appareils : [`docs/runbooks/tester-l-app.md`](../docs/runbooks/tester-l-app.md).

## Prérequis

- **Node.js 24**, installé de préférence avec [nvm](https://github.com/nvm-sh/nvm), qui lit la version dans `.nvmrc` :

```bash
cd frontend
nvm install   # une fois
nvm use       # à chaque nouveau terminal
```

- Le back lancé pour tout ce qui parle au babyphone : `just web` à la racine du dépôt (voir `backend/README.md`). Pour le live et un babyphone simulé : `MARMOTTE_SIMULATION=true` dans `backend/.env`, `just go2rtc` (ffmpeg requis) et la détection lancée sur un fichier (`docs/features/modes-et-etat.md`).

## Installation

```bash
npm ci
```

`npm ci` installe les dépendances aux versions exactes de `package-lock.json`.

## Lancer en développement

```bash
npm run dev
```

L'app s'ouvre sur <http://localhost:5173> et se recharge à chaque modification. Le serveur de Vite relaie `/api` vers `just web` (port 8000) : l'app appelle `/api/…` sur sa propre origine, comme en production.

La page de configuration du Wi-Fi s'essaie à <http://localhost:5173/wifi.html>, avec `just web` en simulation : Vite ajoute à `/api/setup-wifi` l'en-tête et l'origine que nginx et le navigateur donnent sur le Pi (`docs/runbooks/tester-le-reseau.md`).

`npm run dev` n'a **pas de service worker** (un cache cacherait les changements) : ni notifications, ni ouverture hors réseau. Pour essayer l'app construite, avec son service worker :

```bash
npm run build     # produit dist/
npm run preview   # sert dist/ sur http://localhost:4173 et relaie /api vers `just web` (à la racine du dépôt, port 8000)
```

`just web` ne sert aucune page de l'app : sans `npm run dev` ni `npm run preview`, il n'y a pas d'app sur le PC. `npm run preview` sert les mêmes en-têtes que nginx sur le Pi (dont la `Content-Security-Policy`), et c'est son adresse que `MARMOTTE_APP_URL` doit porter dans `backend/.env` (`http://localhost:4173`), avec `MARMOTTE_VAPID_SUBJECT=https://marmotte.example`, pour qu'une notification touchée y mène. `localhost` est un contexte sécurisé : le service worker y marche en `http`. Sur le Pi, il faut l'HTTPS (`docs/runbooks/tester-l-app.md`). Arrêter `npm run preview` avant `npm run e2e` : les parcours lancent le leur sur le même port.

## Le client de l'API

Le client est généré à partir du schéma OpenAPI du back, par [hey-api](https://heyapi.dev/openapi-ts/get-started) (`@hey-api/openapi-ts`, version **0.99.0 figée** : il est encore en 0.x). `just api`, à la racine du dépôt, fait les deux étapes :

```bash
cd backend && uv run python manage.py export_api_schema   # écrit frontend/openapi.json
cd frontend && npm run api:generate                       # génère frontend/src/api/generated/
```

À lancer après tout changement de l'API du back (une route, un champ, un code de refus) ou de sa version, et à commiter avec lui. `openapi.json`, `src/api/generated/` et `src/routeTree.gen.ts` (que le plugin de TanStack Router écrit) sont **versionnés, jamais retouchés à la main**, et exclus d'ESLint et de Prettier ; la CI échoue s'ils ne sont plus à jour.

## Tests et qualité

```bash
npx vitest --run       # tests (npm test : en continu, à chaque modification)
npm run lint           # ESLint
npm run typecheck      # types (TypeScript)
npm run format:check   # mise en forme (Prettier) ; npm run format pour corriger
npm run e2e            # parcours Playwright, sur l'app construite (npm run build d'abord)
```

Depuis la racine du dépôt, `just lint` et `just test` lancent tout, back et front.

Les parcours Playwright (`e2e/`) tournent sur l'app construite, avec un faux babyphone dans la page, sur trois profils : un iPhone en portrait et un iPad Pro en paysage (WebKit), un PC (Chromium). Une fois, les navigateurs, puis les bibliothèques système de WebKit :

```bash
npx playwright install chromium webkit
sudo npx playwright install-deps webkit
```

Playwright lance lui-même `npm run preview` sur le port 4173 et ne réutilise jamais un serveur déjà lancé : un port occupé arrête le run, avec un message qui le dit.

## Construire et déployer

```bash
npm run build     # tsc -b, puis Vite : produit dist/
npm run preview   # sert dist/ en local, pour vérifier
```

`just deploy` (à la racine du dépôt) construit l'app sur le PC (**Node dans le shell** : `nvm use`) et envoie `dist/` dans `/srv/marmotte/frontend/` sur le Pi de dev (créé par `just prepare-pi`), d'où nginx la sert, puis envoie le back. Le Pi n'a pas besoin de Node. Nom, HTTPS et limites : `docs/features/nom-et-https.md`.

## Organisation

```
frontend/
  index.html            page d'entrée (lang="fr")
  wifi.html             page d'entrée de la configuration du Wi-Fi (seconde entrée de Vite)
  openapi.json          schéma exporté du back (versionné ; just api)
  openapi-ts.config.ts  configuration de hey-api
  playwright.config.ts  parcours Playwright
  e2e/                  les parcours, et le faux babyphone qui les sert
  public/               icônes (provisoires), apple-touch-icon, favicon
  src/
    main.tsx            démarre l'app (routeur, cache, flux d'état, service worker)
    services.ts         les objets uniques de l'app (cache, flux, alarme, ouverture)
    router.tsx          le routeur
    sw.ts               le service worker (cache, notifications)
    api/                configuration du client généré, textes des refus ; generated/ : sortie de hey-api
    state/              flux d'état SSE, règles de l'ouverture, « en service », décomptes, pannes, redémarrage, climat
    live/               session du live (WebRTC), image figée, son, zoom
    connection/         diagnostic des coupures, alarme, écran gardé allumé
    device/             identité de l'appareil, installation, notifications, partage
    pwa/                mise à jour du service worker, lecture d'un push
    network/            signal, mot de passe, textes, gestes signalés (réseaux)
    wifi/               la page de configuration du Wi-Fi
    components/         les écrans et leurs pièces
    routes/             une route par fichier ; routeTree.gen.ts est généré
    test/               les faux (API, EventSource, RTCPeerConnection…) des tests
    styles/             variables et styles communs (provisoires)
  vitest.setup.ts       ajoute les vérifications de Testing Library aux tests
  vite.config.ts        réglages de Vite, de TanStack Router, du PWA et de Vitest
  eslint.config.js, .prettierrc, tsconfig*.json
```

L'app ne s'utilise qu'appairée : sur le PC, créer d'abord le code de l'étiquette (`backend/README.md`, « Appairage »). Fonctionnement : `docs/features/appairage.md`.

La logique délicate (flux, live, diagnostic, alarme, appareil, service worker) est dans des modules sans React, avec leurs dépendances injectées, et testée avec une horloge simulée : React se contente d'afficher.

## Conventions

- Chaque usage notable de TanStack (route, `beforeLoad`, `validateSearch`, `queryOptions`, `setQueryData`, invalidation, `useMutation`) porte un commentaire `//` avec le lien de la page précise de sa documentation, et chaque API notable du navigateur (service worker, Push, `RTCPeerConnection`, Wake Lock, Web Audio, `EventSource`…) un lien MDN.
- Aucune requête vers internet depuis l'app : ni police, ni script, ni image, ni serveur STUN venus d'ailleurs.
- Code et identifiants en anglais ; textes de l'interface en français (provisoires : le lot 12 les reprend).
