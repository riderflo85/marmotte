# Lot 8 : appairage et sécurité — plan détaillé

> *Amendé le 2026-12-24 (lot 8), relecture finale* : un appareil remplacé est prévenu lui aussi (« Cet appareil a été retiré du nid », seul message à l'entrée sur invitation ; au retour du super admin, il reçoit aussi « Le super admin a appairé un nouvel appareil ») ; et, en service, seul un destinataire **joignable** (abonnement valide) compte pour la règle du dernier destinataire (retrait, interrupteur, « Je prends les alertes »). Cela remplace ce que le texte ci-dessous dit d'autre.

**Goal:** seuls les appareils du nid utilisent le babyphone : création du nid avec le code de l'étiquette, invitations, retrait, retour du super admin, bouton de réinitialisation, avertissement d'un destinataire sans signe de vie (issue #10).

**Architecture:** un module `marmotte/nest/` porte le nid, les personnes, les invitations et l'appairage ; la clé d'appareil vit sur `Phone`. Une authentification django-ninja posée sur `MarmotteApi` ferme toute l'API par défaut. Deux tâches de `marmotte-web`, de la forme de `Watcher`, coupent le live d'un appareil retiré et surveillent le bouton. Dans l'app, un petit module sans React sait si l'appareil est appairé et arrête le flux, le live et l'alarme sur un 401.

**Tech Stack:** Python 3.14, Django 6, django-ninja, SQLite ; React 19, TypeScript, TanStack Router et Query. Une seule dépendance nouvelle : `uqr` (MIT, sans dépendance) dans le front, pour le QR code.

**Spec:** `docs/plans/2026-12-23-lot-8-appairage-design.md`, validé par l'auteur le 2026-12-23. Le lire en entier avant une tâche.

## Global Constraints

- Voir `docs/plans/2026-11-19-plan-directeur-v1.md` (« Global Constraints ») et `CLAUDE.md` : typage complet, docstrings sous les constantes et les champs, un fichier par objet, tests en classes avec docstring et `# GIVEN / # WHEN / # THEN`, liens MDN et TanStack dans le front, `noqa` et `ignore` jamais nus. Règles `tests.md`, `api.md`, `migrations.md`.
- Branche `feat/10-pairing`. Chaque commit `type(module): description` **attend l'accord de l'auteur** (skill `commit`, une approbation = un commit).
- **Rien de réel dans le dépôt** : ni prénom, ni nom de nid, ni code. Les tests disent « Parent A », « Parent B », « Test burrow ».
- **Aucun secret dans un journal, un message d'erreur ou `__str__`** : ni clé, ni code, ni adresse d'abonnement.
- **Aucun test n'attend vraiment** : horloges injectées, `vi.useFakeTimers()`.
- Les textes de l'app et des notifications sont en français, provisoires jusqu'au lot 12, et disent « appareil ».
- Après tout changement d'une route : `just api`, et `openapi.json` avec le client généré dans le même commit.
- Une tâche est finie quand `just lint` et `just test` passent. De la tâche 2 à la tâche 9, l'app de la branche ne marche pas contre le vrai back : c'est attendu.
- Valeurs :

| Sujet | Valeurs |
|---|---|
| Codes | `CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"`, `INVITATION_CODE_LENGTH = 6`, `LABEL_CODE_LENGTH = 10`, `SECURITY_CODE_MIN_LENGTH = 8`, `SECURITY_CODE_MAX_LENGTH = 128` |
| Invitation | `INVITATION_TTL = timedelta(minutes=5)` |
| Nid | `MAX_DEVICES = 6`, noms de 40 caractères au plus |
| Clé et cookie | `DEVICE_KEY_BYTES = 32`, `COOKIE_MAX_AGE_S = 31_536_000`, `__Host-marmotte-device` (prod), `marmotte-device` (dev) |
| Essais | `MAX_ATTEMPTS = 5`, `ATTEMPTS_WAIT_S = 300.0`, `MAX_TRACKED = 1_000` |
| Signe de vie | `SEEN_EVERY = timedelta(hours=1)`, `ABSENT_AFTER = timedelta(days=7)` |
| Bouton | `RESET_GPIO = 27`, `BUTTON_POLL_S = 1.0`, `RESET_HOLD_READINGS = 10` |

## Review Focus

1. **Tous les appareils passent par nginx, donc par `127.0.0.1`** : si l'adresse transmise est ignorée, un inconnu bloque toute la famille. Deux adresses restent indépendantes à travers un vrai Uvicorn (tâche 3, `test_forwarded_addresses_are_counted_apart`).
2. **Le flux s'ouvre juste après l'appairage**, alors que l'état en mémoire date d'avant : il ne se ferme pas (tâche 5, `test_a_phone_paired_after_the_last_state_keeps_its_stream`).
3. **La dernière notification d'un appareil retiré est refusée par Apple ou Google (410)** : les autres ne reçoivent pas « ne reçoit plus les alertes » (tâche 5, `test_a_dead_subscription_of_a_revoked_phone_tells_nobody`).
4. **Le Pi redémarre ou nginx répond 502** : l'app dit « ne répond pas », jamais « n'est plus appairé » (tâche 8, « a 502 leaves the device paired »).
5. **Deux appareils envoient la même invitation au même moment** : un seul entre (tâche 3, `test_an_invitation_lets_one_device_in`).

---

### Task 1: Le nid, les personnes et les appareils en base

**Files:**
- Create: `backend/marmotte/nest/{__init__,apps}.py`, `nest/models/{__init__,nest,person,invitation}.py`, `nest/utils/{__init__,codes,label}.py`, `nest/management/commands/create_label_code.py`, `nest/tests/…`, migrations `nest/0001_initial`, `nest/0002_invitation`, `phones/0002_forget_unpaired_phones`, `phones/0003_device_key`, `notifications/0004_alter_notification_kind`
- Modify: `phones/models/phone.py`, `common/enums.py`, `notifications/utils/texts.py`, `settings/django/apps.py`, `base/utils/errors.py`, `base/schemas/error.py`, `notifications/tests/factories.py`, `frontend/src/api/refusals.ts` et son test

**Interfaces:**
- Produces :
  - `Nest(name, security_code_hash, created_at)` : `Nest.current() -> Nest | None` ; une seule ligne, par une contrainte sur `pk = 1`.
  - `Person(name, is_admin)` : au plus une ligne avec `is_admin` vrai (`UniqueConstraint` conditionnelle).
  - `Invitation(code_hash, expires_at, inviter: OneToOne → Phone, person: FK → Person | null, person_name: str, replaces: FK → Phone | null)`. Une contrainte exige soit `person`, soit `person_name`.
  - `Phone` gagne `person` (FK, `null`, `SET_NULL`), `key_hash` (64 caractères, `null`, unique), `last_seen_at` (défaut `timezone.now`), `absence_notified_at` (`null`), `revoked_at` (`null`). `receives_alerts` passe à `default=False` ; d'ici à la tâche 4, `subscribe()` crée ses appareils avec `receives_alerts=True`, comme aujourd'hui.
  - `Phone.objects` ne rend que les appareils **actifs** ; `Phone.all_objects` les rend tous. Le code existant est ainsi juste sans être touché, et un oubli va dans le bon sens. Django passe par `_base_manager` pour les relations et les cascades : un `Delivery` d'appareil retiré reste lisible.
  - `codes.py` (sans Django) : `make_code(length: int) -> str` (`secrets`) ; `normalize_code(typed: str) -> str` (majuscules, sans espace ni tiret) ; `hash_token(value: str) -> str` (SHA-256 hexadécimal) ; `normalize_nest_name(name: str) -> str` (NFKD sans accents, `casefold`, `strip`).
  - `label.py` : `LABEL_CODE_FILE_NAME = "label_code"` ; `create_label_code(*, replace: bool = False) -> str` (écrit le hachage de Django, mode `0600`, rend le code en clair ; `FileExistsError` sans `replace`) ; `check_label_code(typed: str) -> bool` (fichier absent : `False`, et un avertissement au journal).
  - `RefusalCode` gagne `NOT_PAIRED`, `CROSS_SITE`, `ADMIN_ONLY`, `TOO_MANY_ATTEMPTS`, `PAIRING_REFUSED`, `NEST_EXISTS`, `NEST_FULL`, `LAST_ADMIN_DEVICE`, `WRONG_SECURITY_CODE`.
  - `ActionRefused(code, detail, *, retry_after_s: int | None = None, phone_name: str | None = None)` ; `ErrorOut` porte les deux mêmes champs, `None` par défaut. `refusal_status` : 401 pour `NOT_PAIRED`, 403 pour `CROSS_SITE` et `ADMIN_ONLY`, 429 pour `TOO_MANY_ATTEMPTS`, le reste inchangé.
  - `NotificationKind` gagne, avec ces textes (normale, chemin `/`) :

| Valeur | Titre | Texte |
|---|---|---|
| `DEVICE_PAIRED` | Nouvel appareil dans le nid | « `<appareil>` peut maintenant utiliser le babyphone » |
| `ADMIN_RECOVERED` | Le super admin a appairé un nouvel appareil | « `<appareil>` » |
| `DEVICE_REMOVED` | Cet appareil a été retiré du nid | « Il ne reçoit plus les alertes du babyphone » |
| `NEST_ERASED` | Le nid a été effacé | « Pour utiliser le babyphone, appaire de nouveau cet appareil » |
| `DEVICE_ABSENT` | `<appareil>` ne donne plus signe de vie | « Marmotte n'y a pas été ouverte depuis N jours. Ouvre-la pour vérifier ses alertes. » |

  - `notification_content` et `enqueue` reçoivent en plus `days: int | None = None`, exigé par `DEVICE_ABSENT`, comme `phone_name` par les trois qui nomment un appareil.
  - `factories.py` : `make_person(name="Parent A", is_admin=False) -> Person` ; `make_phone(..., person: Person | None = None, key: str | None = None)`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestCodes` : 1 000 codes n'ont que des signes de `CODE_ALPHABET` ; `normalize_code(" abc-2 3k ") == "ABC23K"` ; `normalize_nest_name("  Le Térrier ") == normalize_nest_name("le terrier")`.
  - `TestLabelCode` : le code rendu est accepté, écrit en minuscules avec un tiret aussi ; le fichier ne contient pas le code ; un second appel lève `FileExistsError` et garde l'ancien ; sans fichier, `check_label_code` rend `False`.
  - `TestPhoneManagers` : un appareil retiré est absent de `Phone.objects`, de `recipients()` et de `launch_refusal()`, présent dans `Phone.all_objects`, et `delivery.subscription.phone` le rend encore.
  - `TestModels` : deuxième super admin, deuxième nid, invitation sans personne ni nom : `IntegrityError`.
  - `TestForgetUnpairedPhones` (avec `MigrationExecutor`) : un appareil, son abonnement et une livraison disparaissent, et `ModeState.service` passe de `sieste` à `none`.
  - Une assertion par nouveau statut de `refusal_status`, et par texte du tableau.
- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/nest marmotte/phones marmotte/base marmotte/notifications -m "not hardware and not model and not bench"`. Expected : échecs d'import.
- [ ] **Step 3: Implémenter.** `phones/0002` contient seulement le `RunPython` (retour arrière : `noop`), et dépend de `notifications/0003` et `modes/0002` ; `phones/0003` dépend de `nest/0001` ; `nest/0002` dépend de `phones/0003`.
- [ ] **Step 4: Front** : un texte par nouveau code dans `refusals.ts` ; `ApiRefusal` gagne `retryAfterS: number | null` et `phoneName: string | null`. Puis `just api`.
- [ ] **Step 5: Vérifier** : la commande de l'étape 2 passe, et `uv run python manage.py makemigrations --check` ne trouve rien.
- [ ] **Step 6: Commit** : `feat(nest): store the nest, its people and the device keys`

---

### Task 2: Fermer l'API

**Files:**
- Create: `backend/marmotte/nest/utils/{device_key,auth,seen}.py`, `backend/marmotte/settings/project/pairing.py`, `backend/marmotte/nest/tests/test_auth.py`
- Modify: `api.py`, `base/views/health.py`, `status/views/state.py`, `settings/{base,prod}.py`, `marmotte/conftest.py`, `base/tests/test_uvicorn.py`, les tests de `*/tests/tests_views/`, les docstrings « Not authenticated yet »

**Interfaces:**
- Consumes : `Phone.key_hash`, `hash_token`, les codes de refus (tâche 1).
- Produces :
  - `device_key.py` : `make_device_key() -> str` ; `set_device_cookie(response: HttpResponse, key: str) -> None` (`HttpOnly`, `SameSite=Strict`, `Path=/`, `COOKIE_MAX_AGE_S`, nom et `Secure` lus dans `settings.DEVICE_COOKIE_NAME` et `settings.DEVICE_COOKIE_SECURE`).
  - `auth.py` : `require_same_origin(request: HttpRequest) -> None` lève `ActionRefused(CROSS_SITE)` pour une méthode autre que `GET` et `HEAD` sans `Sec-Fetch-Site: same-origin` ; `class DeviceKeyAuth(APIKeyCookie)`, construite avec `csrf=False`, dont `authenticate` rend le `Phone` (avec `person` chargée) ou `None` ; `class PublicSameOrigin`, pour les `POST` publics, rend `True` après `require_same_origin` ; `calling_phone(request: HttpRequest) -> Phone` ; `require_admin(phone: Phone) -> None`.
  - Une méthode **synchrone** suffit : django-ninja la lance dans un fil pour une vue asynchrone (`AsyncOperation._run_authentication`, vérifié dans la version installée).
  - `seen.py` : `touch_seen(phone: Phone, now: datetime) -> None` : au plus un `UPDATE` par `SEEN_EVERY`, qui remet aussi `absence_notified_at` à vide. Une base occupée (`OperationalError`) est journalisée et ne refuse pas la requête.
  - `api = MarmotteApi(…, auth=DeviceKeyAuth())`, avec deux gestionnaires : `AuthenticationError` → 401 `not_paired`, `ActionRefused` → `refusal_status`. `/health` reçoit `auth=None`.
  - `conftest.py` : fixtures `admin_phone`, `phone_client: Client` et `async_phone_client: AsyncClient`, avec le cookie et `Sec-Fetch-Site: same-origin`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestClosedApi::test_every_route_needs_a_key` parcourt le schéma OpenAPI : chaque route hors de `PUBLIC_ROUTES` répond 401, code `not_paired`, sans cookie. `PUBLIC_ROUTES` est écrit en toutes lettres dans le test ; la tâche 3 y ajoute ses quatre routes. Un second test vérifie que le schéma ne contient aucune route publique hors de cette liste.
  - `TestDeviceKeyAuth` : clé juste, inconnue, d'un appareil retiré ; même résultat sur une vue synchrone (`/api/preferences`) et sur le flux asynchrone.
  - `TestSameOrigin` : un `PATCH` avec la clé, sans l'en-tête, avec `same-site`, puis avec `cross-site` : 403 `cross_site` ; un `GET` passe sans l'en-tête.
  - `TestTouchSeen` : 59 min plus tard, aucune écriture ; 61 min plus tard, une.
  - `TestStateCookie` : `GET /api/state` repose le cookie avec tous ses attributs ; en réglages de prod, il s'appelle `__Host-marmotte-device`, il est `Secure`, et n'a pas de `Domain`.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/nest/tests/test_auth.py`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, puis passer les tests de vues existants aux nouvelles fixtures. `test_uvicorn.py` crée un appareil dans sa base avant d'ouvrir le flux.
- [ ] **Step 4: Vérifier** : toute la suite du back passe ; `just api`.
- [ ] **Step 5: Commit** : `feat(backend): require a device key on the whole API`

---

### Task 3: Entrer dans le nid

**Files:**
- Create: `nest/utils/{attempts,pairing,revoke}.py`, `nest/schemas/{pairing,invitation}.py`, `nest/views/{pairing,invitation}.py`, `nest/api_urls.py`, `nest/tests/{test_attempts,test_pairing}.py`, `nest/tests/tests_views/{test_pairing,test_invitation}.py`
- Modify: `api.py`, `base/tests/test_uvicorn.py`

**Interfaces:**
- Consumes : tâches 1 et 2.
- Produces :
  - `attempts.py` : `class AttemptLimiter(monotonic: Callable[[], float] = time.monotonic)`, protégée par un verrou : `check(key: str) -> None` (lève `TOO_MANY_ATTEMPTS` avec `retry_after_s`), `failed(key: str) -> None`, `succeeded(key: str) -> None`. Au-delà de `MAX_TRACKED`, la clé la plus ancienne sort. `limiter` : l'instance du processus, vidée par une fixture automatique. `address_key(request: HttpRequest) -> str` : l'IPv4 entière, ou le `/64` d'une IPv6 ; une IPv4 écrite en IPv6 (`::ffff:…`) redevient une IPv4.
  - `pairing.py`, chaque fonction en une transaction, `now` injectable :
    - `create_nest(label_code, nest_name, security_code, person_name, device_name) -> tuple[Phone, str]` (l'appareil et sa clé en clair) ;
    - `create_invitation(inviter: Phone, *, person_id: int | None, person_name: str | None, replaces_id: int | None) -> tuple[Invitation, str]` ;
    - `join_nest(nest_name, security_code, invitation_code, device_name) -> tuple[Phone, str]` ;
    - `recover_admin(label_code, security_code, device_name) -> tuple[Phone, str]`.
  - `revoke.py` : `revoke_phone(phone: Phone, now: datetime, *, notify: NotificationKind | None) -> None`, à appeler dans une transaction. Elle met la notification en file **avant** de dater `revoked_at`, vide `key_hash`, coupe `receives_alerts`, supprime les invitations faites par l'appareil ou qui le remplacent, puis la personne si c'était son dernier appareil actif et qu'elle n'est pas super admin.
  - Routes : `GET /api/pairing` → `{"nest_exists": bool}` ; `POST /api/pairing/nest`, `/join` et `/recover` → 201 `PairedOut(phone_id: int, receives_alerts: bool)` avec le cookie ; `POST /api/nest/invitations` → 201 `InvitationOut(code: str, expires_in_s: int, app_url: str)`.

Règles que les signatures ne disent pas :

- **Ordre des contrôles** de `join_nest` : essais, nom et invitation (SHA-256), puis code de sécurité (lent), puis place libre. Tout échec avant la place : `PAIRING_REFUSED`, le même message, et un essai compté. `NEST_FULL` porte `phone_name` et ne compte pas d'essai.
- `create_nest` : `NEST_EXISTS` si un nid existe, avant tout hachage. `recover_admin` sans nid : `PAIRING_REFUSED`.
- **Inviter** : `person_id` du super admin, ou `replaces_id` d'un de ses appareils, par un membre : `ADMIN_ONLY`. `replaces_id` doit être un appareil de la personne visée. Nid plein sans remplacement : `NEST_FULL`.
- **Remplacer** : si l'ancien recevait les alertes, le nouveau est destinataire dès l'entrée ; l'ancien est retiré par `revoke_phone(…, notify=None)`, sans les refus du retrait.
- **Appareil nommé par `NEST_FULL`** : le plus petit `last_seen_at`.
- **Retour du super admin** : un seul appareil à lui, il est remplacé ; plusieurs, le nouveau s'ajoute ; plusieurs et nid plein, il remplace le sien au plus petit `last_seen_at`. `ADMIN_RECOVERED` part à tous les autres appareils actifs.
- `DEVICE_PAIRED` part à l'appareil qui invite et aux appareils du super admin, une fois chacun, jamais au nouveau.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestAttemptLimiter` : 5 échecs puis refus, `retry_after_s == 300` ; à 300 s, accepté ; une réussite remet à zéro ; deux clés indépendantes ; `2001:db8::1` et `2001:db8::2` partagent la leur, pas `192.0.2.1` et `192.0.2.2` ; 1 001 clés n'en gardent que 1 000.
  - `TestCreateNest`, `TestCreateInvitation`, `TestJoinNest`, `TestRecoverAdmin` : un test par règle ci-dessus, plus : invitation à 5 min pile refusée ; déjà utilisée refusée ; une erreur ne la consomme pas ; une seconde du même appareil annule la première ; code de sécurité de 7 caractères refusé (422) ; `make_password` et `check_password` jamais appelés quand l'invitation est fausse.
  - `test_an_invitation_lets_one_device_in` : deux entrées avec le même code dans deux fils, sur une base en fichier (modèle : `base/tests/concurrent_writer.py`) : une réussite, un `PAIRING_REFUSED`, un seul appareil de plus.
  - `test_forwarded_addresses_are_counted_apart`, dans `test_uvicorn.py` : 6 échecs avec `X-Forwarded-For: 192.168.1.50` donnent 429 au sixième ; le même appel avec `192.168.1.51` répond 409.
  - `TestPairingViews` : statuts, cookie présent sur les trois réussites et absent des refus, aucun code dans le journal (`caplog`).
- [ ] **Step 2: Lancer** `uv run pytest marmotte/nest marmotte/base/tests/test_uvicorn.py`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, ajouter les quatre routes à `PUBLIC_ROUTES`, puis `just api`.
- [ ] **Step 4: Vérifier** : la commande de l'étape 2 passe, puis toute la suite.
- [ ] **Step 5: Commit** : `feat(nest): create, join and recover the nest with codes`

---

### Task 4: L'appareil qui appelle

**Files:**
- Create: `nest/schemas/nest.py`, `nest/views/nest.py`, `nest/tests/tests_views/test_nest.py`
- Modify: `notifications/utils/subscriptions.py`, `notifications/views/subscription.py`, `notifications/schemas/` (`SubscriptionIn` perd `name`), `phones/views/phone.py`, `phones/schemas/phone.py`, `notifications/push_test/` (la page n'envoie plus de nom), leurs tests ; dans le front, seulement ce que le nouveau client oblige à changer pour compiler (`src/device/notifications.ts`, `src/state/recipients.ts`, `src/components/{PhonesScreen,SettingsScreen}.tsx`, `src/test/stateFixture.ts`)

**Interfaces:**
- Consumes : `calling_phone`, `require_admin`, `revoke_phone`.
- Produces :
  - `subscribe(phone: Phone, endpoint: str, p256dh: str, auth: str) -> tuple[PushSubscription, bool]`.
  - `PATCH /api/phones/{id}` : `PhonePatchIn(receives_alerts: bool | None = None, name: str | None = None)` ; `name` pour un appareil de la même personne seulement, sinon 403 `admin_only`.
  - `POST /api/phones/take-alerts`, sans identifiant ; l'ancienne route disparaît.
  - `PhoneOut` gagne `person_id: int` et `last_seen_at: datetime`. `last_seen_at` change au plus une fois par heure : le flux ne renvoie pas l'état plus souvent.
  - `GET /api/nest` → `NestOut(name: str, people: list[PersonOut(id, name, is_admin)], phone_id: int, person_id: int, is_admin: bool)`.
  - `PATCH /api/nest` → `NestPatchIn(name: str | None, security_code: str | None, current_security_code: str | None)`, réservé au super admin. Changer le code exige `current_security_code` ; faux : 409 `wrong_security_code`, compté par appareil (clé `phone:<id>`).

Règles de `subscribe` :

- le **premier** abonnement d'un appareil (il n'a pas encore de `PushSubscription`) met `receives_alerts` à vrai ; un renvoi ne touche jamais ce choix ;
- une adresse connue sous un autre appareil **de la même personne** passe à celui qui appelle, et l'ancien est retiré (`notify=None`) ;
- sous un appareil d'une **autre personne**, elle passe aussi, sans retrait.

- [ ] **Step 1: Écrire les tests qui échouent** : un test par règle et par droit ci-dessus ; un appareil sans abonnement n'est pas compté comme destinataire, donc couper le dernier vrai est refusé en service (`last_recipient`) ; une ancienne ligne de la même personne ne reste pas destinataire après le passage de l'adresse.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/notifications marmotte/phones marmotte/nest`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, puis `just api`.
- [ ] **Step 4: Vérifier** : toute la suite du back passe.
- [ ] **Step 5: Commit** : `feat(phones): act on the calling device instead of an id`

---

### Task 5: Retirer un appareil

**Files:**
- Create: `phones/utils/removal.py`, `phones/tests/test_removal.py`, `live/utils/live_sessions.py`, `live/tests/test_live_sessions.py`
- Modify: `phones/views/phone.py`, `live/views/offer.py`, `status/runtime.py`, `status/utils/{stream,loop_task}.py`, `status/views/events.py`, `notifications/service.py`, `notifications/utils/processing.py`, `status/tests/fakes.py`, leurs tests

**Interfaces:**
- Consumes : `revoke_phone`, `limiter`, `Go2rtcApi.restart()`.
- Produces :
  - `remove_phone(caller: Phone, target_id: int, security_code: str | None, *, now: datetime | None = None) -> None`. Refus, dans l'ordre : appareil inconnu (404), `LAST_ADMIN_DEVICE`, `LAST_RECIPIENT`, `TOO_MANY_ATTEMPTS`, `WRONG_SECURITY_CODE`. Le dernier appareil du super admin est refusé à tout le monde, lui compris.
  - `POST /api/phones/{id}/remove`, corps `{"security_code": str | null}` → 204.
  - `class LiveSessions` (forme de `Watcher`, `name = "live cutter"`, `every_s = 1.0`) : `note(phone_id: int) -> None`, `cut(phone_ids: Iterable[int]) -> None` (les deux depuis n'importe quel fil), `tick()`, `forget()`, `aclose()`. `WebRuntime.live_sessions: LiveSessions`.
  - `state_stream(source, *, still_paired: Callable[[StateOut], Awaitable[bool]], …)` finit quand `still_paired` rend `False`.

Règles :

- `LiveSessions` part de « inconnu » : jusqu'à sa première relance, tout `cut` relance go2rtc. Ensuite, seulement si un des appareils a été noté. `tick` vide l'ensemble **avant** d'attendre `restart()` ; `Go2rtcRefused` garde la relance en attente pour le tour suivant.
- `post_offer` appelle `note` avant le relais, puis vérifie que l'appareil est toujours actif ; sinon 401, et `cut`. Un retrait pendant la négociation ne laisse donc pas de live ouvert.
- `still_paired` cherche d'abord l'appareil dans `state.recipients`. Absent, il interroge la base une fois avant de conclure. `stream_state` appelle aussi `touch_seen` à chaque état envoyé.
- `_record_gone` n'annonce rien quand l'appareil est retiré.
- `purge_old` supprime en plus les appareils retirés qui n'ont plus de livraison en attente.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestRemovePhone` : le tableau des droits du design, une ligne par cas (`pytest.mark.parametrize`) ; `LAST_RECIPIENT` en Sieste, en compte à rebours et en Surveillance, pas hors service ; un code faux 5 fois bloque cet appareil, pas un autre.
  - `test_goodbye_is_delivered_after_the_removal` : retrait, puis un tour de `NotificationService` : l'envoi est fait, et la ligne ne part qu'à la purge suivante.
  - `test_a_dead_subscription_of_a_revoked_phone_tells_nobody` (410).
  - `TestStateStream` : `test_a_removed_phone_ends_the_stream`, `test_a_phone_paired_after_the_last_state_keeps_its_stream`.
  - `TestLiveSessions` : inconnu au départ → relance ; appareil jamais noté après une relance → pas de relance ; noté → une relance ; refus → nouvel essai au tour suivant ; `cut` de deux appareils → une seule relance.
  - `test_an_offer_answered_after_the_removal_is_cut`.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/phones marmotte/live marmotte/status marmotte/notifications`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, puis `just api`.
- [ ] **Step 4: Vérifier** : toute la suite du back passe.
- [ ] **Step 5: Commit** : `feat(phones): remove a device and cut what it had open`

---

### Task 6: Le bouton de réinitialisation

**Files:**
- Create: `common/reset_button.py`, `nest/utils/{reset,button_watch}.py`, `nest/tests/{test_reset,test_button_watch}.py`, `nest/tests/test_hardware.py`
- Modify: `common/simulation.py`, `base/management/commands/simulate.py`, `status/runtime.py`, `status/utils/loop_task.py`, `system/prepare-pi.sh`, leurs tests

**Interfaces:**
- Consumes : `revoke_phone`, `end_service`, `LiveSessions.cut`.
- Produces :
  - `reset_button.py` : `class ButtonError(Exception)` ; `type ReadButton = Callable[[], bool]` (vrai : appuyé) ; `read_reset_button() -> bool` lance `pinctrl get 27` (2 s au plus) : `lo` = appuyé, `hi` = relâché, tout le reste lève `ButtonError` ; `simulated_reset_button(run_dir: Path) -> ReadButton`.
  - `SimulationState.reset_button_until_s: float | None = None` ; `simulate reset-button` le met à 12 s plus tard sur l'horloge monotone.
  - `reset_nest(boot: BootReading, *, now: datetime | None = None) -> list[int]` : les identifiants retirés. En maintenance : `ActionRefused(MAINTENANCE)`.
  - `class ResetButtonWatcher` (forme de `Watcher`, `name = "reset button"`, `every_s = BUTTON_POLL_S`), construite avec `read: ReadButton` et `reset: Callable[[], Awaitable[None]]`. `WebRuntime.reset_button: ResetButtonWatcher | None` : le vrai sur le Pi, le simulé en simulation, `None` ailleurs (`pinctrl` absent).

`reset_nest`, en une transaction : terminer le service s'il y en a un (« Sieste terminée » part comme d'habitude), `NEST_ERASED` à chaque appareil par `revoke_phone`, puis supprimer invitations, personnes et nid. Sans nid, elle ne fait rien.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestResetButtonWatcher`, tour par tour : 9 lectures puis relâché → rien ; 10 → une réinitialisation ; tenu 30 → une seule ; relâché puis 10 → une seconde ; appuyé dès le premier tour et sans fin → rien ; une `ButtonError` au milieu remet à zéro ; `reset` qui échoue : l'erreur sort, et 10 nouvelles lectures après un relâchement réessaient.
  - `TestResetNest` : en Sieste, en Surveillance, hors service, en maintenance (rien ne change), sans nid ; réglages et fichier de l'étiquette gardés ; ensuite `create_nest` accepte le code de l'étiquette.
  - `test_reads_pinctrl` sur les sorties `27: ip pu | lo // GPIO27 = input`, `… | hi …`, vide, et code de sortie 1.
  - `test_hardware.py`, marqué `hardware` : GPIO 27 est une entrée tirée vers le haut, et se lit relâché.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/nest marmotte/base -m "not hardware and not model and not bench"`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** `prepare-pi.sh` : ajouter `"gpio=27=ip,pu"` à `BOOT_LINES`, et l'expliquer dans le commentaire au-dessus.
- [ ] **Step 4: Vérifier** : la suite passe ; `bash -n system/prepare-pi.sh`. Sur le PC : créer un nid, `simulate reset-button`, puis `GET /api/pairing` répond `false` en moins de 15 s.
- [ ] **Step 5: Commit** : `feat(nest): reset the nest with the hidden button`

---

### Task 7: Un destinataire sans signe de vie

**Files:**
- Create: `phones/utils/absence.py`, `phones/tests/test_absence.py`
- Modify: `modes/utils/actions.py`, `modes/views/mode.py`, leurs tests

**Interfaces:**
- Consumes : `touch_seen`, `DEVICE_ABSENT`.
- Produces : `tell_absent_recipients(now: datetime, launched_by: Phone) -> None` ; `launch_sieste(…, launched_by: Phone | None = None)`, qui l'appelle à la fin de sa transaction quand `launched_by` est donné.

Un appareil est absent quand il est dans `recipients()`, que `now - last_seen_at > ABSENT_AFTER` et que `absence_notified_at` est vide. Chaque absent donne une notification, envoyée aux destinataires qui ne sont pas absents et à `launched_by`, sans doublon. `days` est le nombre de jours entiers.

- [ ] **Step 1: Écrire les tests qui échouent** : 7 jours pile → rien ; 7 jours et 1 s → une ; deuxième lancement → rien ; revenu puis absent de nouveau → une ; deux absents → deux notifications, aucune vers eux ; seul destinataire absent, Sieste lancée par un PC abonné → le PC la reçoit ; `last_seen_at` dans le futur → rien ; lancer la Surveillance → rien ; un lancement refusé n'écrit rien.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/phones marmotte/modes`. Expected : FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Vérifier** : la commande passe, puis toute la suite du back.
- [ ] **Step 5: Commit** : `feat(phones): tell when a recipient shows no sign of life`

---

### Task 8: L'app sait si elle est appairée

**Files:**
- Create: `frontend/src/state/pairing.ts`, `pairing.test.ts`, `frontend/src/components/UnpairedScreen.tsx` et son test, `frontend/src/routes/unpaired.tsx`
- Modify: `src/api/client.ts`, `src/services.ts`, `src/main.tsx`, `src/state/{stateStream,opening}.ts`, `src/connection/monitor.ts`, `src/components/{AppShell,Banners}.tsx`, la session du live (`src/live/`), `src/device/{identity,notifications}.ts`, leurs tests

**Interfaces:**
- Consumes : 401 `not_paired`.
- Produces :
  - `class PairingStore(storage: Storage | null)` : `snapshot(): "unknown" | "paired" | "unpaired"`, `subscribe(listener)`, `markPaired()`, `markUnpaired()`, `wasPaired(): boolean` (clé `marmotte.paired`). `usePairing()`. Instance `pairing` dans `services.ts`.
  - `configureApiClient(apiClient, { onUnpaired }: { onUnpaired: () => void })` : appelé pour un `ApiRefusal` de statut 401 et de code `not_paired`, et rien d'autre.
  - `StateStream` reçoit `checkPairing: () => Promise<void>` : appelé **avant** de rouvrir une source fermée pour de bon ; il lit `GET /api/state`.
  - `openingTarget` reçoit `pairing` et `wasPaired`, et passe avant ses règles actuelles : non appairé et déjà appairé → `/unpaired` ; non appairé et neuf → `/welcome`, **même depuis `/live`**.
  - `notificationsEnabled` et `EnableResult` ne dépendent plus de `phoneId`. `PHONE_ID_KEY` et `useDevicePhoneId` disparaissent ; « mon appareil » vient de `GET /api/nest`, dont la requête (`getNestOptions`) est invalidée quand la liste des appareils de l'état change.

`main.tsx` relie le tout : `unpaired` → `stateStream.stop()`, `alarm` arrêtée et désarmée, live fermé, cache vidé, aller à la bonne route ; `paired` → `stateStream.start()`. À chaque ouverture, l'état est lu une fois, même sur `/live`, **sans** retarder l'écran du live.

`UnpairedScreen` : titre « Cet appareil n'est plus appairé », puis les trois façons de revenir (invitation, retour du super admin, bouton caché), et un bouton « Appairer cet appareil » vers `/welcome`. Pas de barre de navigation.

- [ ] **Step 1: Écrire les tests qui échouent** : « a 401 not_paired marks the device unpaired » ; « a 502 leaves the device paired » ; « a network failure leaves the device paired » ; « a removal during the live stops the live and never rings » (2 min 30 de temps simulé après le 401) ; « a stream closed by a 401 is not reopened » ; « a stream closed by a 502 is reopened » ; « pairing starts the stream again » ; les cas de `openingTarget` ; « the state is read once when the app opens on the live ».
- [ ] **Step 2: Lancer** `cd frontend && npx vitest --run src/state src/connection src/live src/api`. Expected : FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Vérifier** : `npm run lint`, `npm run typecheck`, `npx vitest --run`.
- [ ] **Step 5: Commit** : `feat(frontend): stop quietly when the device is no longer paired`

---

### Task 9: L'appairage dans le premier lancement

**Files:**
- Create: `src/components/pairing/{PairingStep,CreateNestForm,JoinNestForm,RecoverForm}.tsx` avec styles et tests, `src/components/useCountdown.ts`
- Modify: `src/device/welcomeSteps.ts`, `src/device/platform.ts`, `src/components/{WelcomeFlow,WelcomeScreen}.tsx`, leurs tests

**Interfaces:**
- Consumes : les trois routes d'appairage, `PairingStore`.
- Produces :
  - `WelcomeStep = "install" | "pairing" | "notifications"` : le nom de l'appareil passe dans les formulaires de l'appairage. `firstWelcomeStep({ installed, paired })` : appairé → `notifications` ; non appairé et installé → `pairing`.
  - `mustInstallToOwn(platform: Platform): boolean` : vrai sur iPhone, iPad et **Android** non installés, faux sur PC.
  - `PairingStep({ platform, onPaired: (paired: PairedOut) => void })`.

Comportement :

- `GET /api/pairing` choisit entre « Créer le nid » et « Rejoindre le nid ». Sans réponse : « Le babyphone ne répond pas. » et « Réessayer », jamais un formulaire au hasard.
- Quand `mustInstallToOwn`, « Créer le nid » et le retour du super admin sont remplacés par « Installe d'abord Marmotte sur cet appareil » et un retour à l'étape d'installation. « Rejoindre » reste possible ; sur iPhone et iPad seulement, il prévient que l'app installée ensuite sera à appairer à part.
- Champs : le code de sécurité est un `input type="password"` avec un bouton « Afficher », `autoComplete="off"` ; les codes tirés au sort ont `autoCapitalize="characters"`. À la création, le code de sécurité se saisit deux fois.
- `too_many_attempts` : le bouton est grisé et le temps restant s'affiche (`retryAfterS`, `useCountdown`). `nest_full` : « Le nid a déjà 6 appareils. `<nom>` n'a pas ouvert Marmotte depuis le plus longtemps : retire-le depuis un autre appareil. »
- Le bouton est grisé pendant l'envoi : un double toucher n'envoie qu'une requête.
- Après la création : un écran rappelle de noter le code de sécurité et conseille un deuxième appareil, avec « J'ai noté le code ».
- Si `receives_alerts` est vrai après un remplacement, l'étape des notifications dit : « L'appareil remplacé recevait les alertes. Active les notifications pour les recevoir ici. »

- [ ] **Step 1: Écrire les tests qui échouent** : un test par ligne de comportement ci-dessus, `mustInstallToOwn` sur les six cas (iPhone, iPad, Android ; installés ou non) et le PC, et la reprise après un rechargement (appairé → notifications).
- [ ] **Step 2: Lancer** `npx vitest --run src/components src/device`. Expected : FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Vérifier** comme à la tâche 8, puis à la main avec `just web` et `npm run dev` : `create_label_code`, créer le nid sur le PC.
- [ ] **Step 5: Commit** : `feat(frontend): pair the device during the first launch`

---

### Task 10: L'écran des appareils et les réglages du nid

**Files:**
- Create: `src/components/nest/{InviteDialog,RemoveDialog,QrCode,NestSettings}.tsx` avec styles et tests, `src/state/lastSeen.ts` et son test
- Modify: `frontend/package.json` (`uqr`), `src/components/{PhonesScreen,SettingsScreen,NavBar}.tsx`, `src/state/recipients.ts`, leurs tests

**Interfaces:**
- Consumes : `GET` et `PATCH /api/nest`, `/api/nest/invitations`, `/api/phones/{id}/remove`, `/api/phones/take-alerts`.
- Produces : `lastSeenText(lastSeenAt: string, now: number): string` : « Vu à l'instant » sous 2 h (la date n'est écrite qu'une fois par heure), « Vu il y a N heures » sous 48 h, puis « Vu il y a N jours » ; une date future donne « Vu à l'instant ». `QrCode({ text, label })` dessine un `<svg>` depuis `encode(text).data` de `uqr`, sans `dangerouslySetInnerHTML`, noir sur blanc dans les deux thèmes, avec `role="img"`.

Comportement :

- « Téléphones » devient « Appareils » partout ; la route `/phones` reste. Les appareils sont groupés par personne, celui qui appelle en premier.
- **Inviter** : choisir la personne (celle du super admin n'est proposée qu'à lui) ou en saisir une ; si elle a des appareils, « C'est un appareil en plus » ou « Il remplace… ». Puis le QR code de `app_url`, le code en grand (`ABC 234`) et son décompte. À la fin : « Ce code a expiré » et « Nouveau code ». Quand un appareil de plus apparaît dans l'état : « `<nom>` a rejoint le nid », et le code disparaît.
- **Retirer** : confirmation, avec le code de sécurité si un membre retire l'appareil d'un autre. Le dernier appareil du super admin et le dernier destinataire en service sont grisés, avec leur raison. Retirer cet appareil-ci le dit clairement, puis mène à l'écran de la tâche 8. Après le dernier appareil d'une personne, le super admin voit : « Pense à changer le code de sécurité. »
- **Réglages du nid**, super admin seulement : le nom ; le code de sécurité, avec l'ancien et le nouveau deux fois.

- [ ] **Step 1: Écrire les tests qui échouent** : un test par ligne ci-dessus, pour un membre et pour le super admin quand les droits diffèrent ; `lastSeenText` aux bornes (1 h 59, 2 h, 47 h 59, 48 h, futur) ; le contraste du QR code en thème sombre (`fill` et fond fixes).
- [ ] **Step 2: Lancer** `npx vitest --run src/components src/state`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** `npm install uqr`, puis vérifier que `npm run build` ne contacte rien et que la CSP actuelle suffit.
- [ ] **Step 4: Vérifier** comme à la tâche 8, puis à la main avec deux navigateurs sur le PC : inviter, rejoindre, retirer.
- [ ] **Step 5: Commit** : `feat(frontend): manage the devices of the nest`

---

### Task 11: Parcours Playwright et documentation

**Files:**
- Create: `frontend/e2e/pairing.spec.ts`, `docs/features/appairage.md`, `docs/runbooks/tester-l-appairage.md`
- Modify: `frontend/e2e/fakeBabyphone.ts`, `frontend/e2e/welcome.spec.ts`, et la liste « Documentation à mettre à jour » du design

- [ ] **Step 1: Parcours.** `Scenario` gagne `paired?: boolean` (vrai par défaut) et `nestExists?: boolean`. `pairing.spec.ts`, sur les trois profils : créer le nid ; rejoindre ; un code faux ; être retiré pendant le live (l'écran s'affiche, aucune alarme après 3 min d'horloge simulée) ; créer refusé dans un onglet d'iPhone. Lancer `npm run build && npm run e2e`. Expected : tout passe.
- [ ] **Step 2: Documentation** (skill `write-doc`). `appairage.md` : données, clé et cookie, routes publiques, codes, droits, retrait, bouton, limites connues. Le runbook : câblage du bouton (GPIO 27, broche 13, masse broche 14, et l'avertissement sur GPIO 17 voisin), création du code de l'étiquette, puis les sept points du livrable.
- [ ] **Step 3: Mentions datées** dans les specs et le document technique ; retirer « pas protégée avant le lot 8 » partout. Expected : `grep -rn "avant le lot 8\|jusqu'au lot 8" docs/features docs/runbooks` ne rend rien.
- [ ] **Step 4: Backlog local** : l'entrée 13 corrigée sur F-34. Elle et l'entrée 17 passent à « Traité » à la fusion.
- [ ] **Step 5: Commits** : `test(frontend): cover the pairing journeys`, puis `docs(docs): describe the pairing and its trial`

---

### Task 12: Livrable sur le Pi (avec l'auteur)

- [ ] **Step 1: Préparer.** Prévenir l'auteur : la migration **supprime les appareils actuels** et met fin à toute Sieste. Câbler le bouton, Pi éteint. `just prepare-pi`, redémarrer, `just deploy`, relancer les services, `create_label_code` sur le Pi.
- [ ] **Step 2: Matériel** : `uv run pytest -m hardware marmotte/nest`. Expected : PASS.
- [ ] **Step 3: Les points 1 à 6** de « Livrable sur le vrai matériel » du design, dans l'ordre. Pour le point 1, les trois commandes `curl --max-time 5` répondent 401. Au point 4, noter le temps avant l'arrêt de l'image et avant le retour du live d'un autre appareil.
- [ ] **Step 4: Point 7** : noter la date de départ. Le résultat s'ajoute plus tard, sans retenir la fusion.
- [ ] **Step 5: Résultats** dans `docs/plans/resultats-tests-prealables.md`, section « Lot 8 », sans nom ni code réels. **Commit** : `docs(docs): record the trials of lot 8`
- [ ] **Step 6: Relecture finale** de la branche par un relecteur neuf, puis skills `pre-push` et `pr-create`, avec l'accord de l'auteur à chaque action publique.
