# Lot 7 : nom et HTTPS — plan détaillé

**Goal:** l'app s'ouvre en `https://sentinelle.<domaine>.fr`, sans port, sur tout réseau où le Pi est branché, partage de connexion compris ; le nom suit l'adresse du Pi, le certificat se renouvelle seul, le live repart après un changement d'adresse, et les pannes se disent (issue #9).

**Architecture:** nginx (ports 80 et 443) sert l'app construite et relaie `/api` vers Uvicorn, qui n'écoute plus que `127.0.0.1`. nginx et nftables limitent les abus. Deux nouvelles tâches `asyncio` de `marmotte-web`, de la même forme que `CameraWatcher` : `NameWatcher` tient les enregistrements DNS à jour chez Infomaniak et relance go2rtc quand le réseau change ; `CertificateWatcher` lit le certificat que nginx sert. Une minuterie systemd renouvelle le certificat par certbot.

**Tech Stack:** nginx 1.26.3, nftables 1.1.3, systemd, certbot 5.10.0 et certbot-dns-infomaniak 0.3.3 (par `uv tool`), go2rtc 1.9.15 ; Python 3.14, Django 6, httpx, cryptography ; React 19, TypeScript. **Aucune nouvelle dépendance** du back ni du front.

**Spec:** `docs/plans/2026-12-15-lot-7-nom-https-design.md` (validé par l'auteur le 2026-12-15, amendé le même jour) ; `docs/fonctionnel/specs-fonctionnelles.md` ; `docs/technique/choix-techniques-et-architecture.md` § 6.3, § 11, § 16.2, § 17, § 21 ; journal D121 à D126.

## Global Constraints

- Voir `docs/plans/2026-11-19-plan-directeur-v1.md` (« Global Constraints ») et `CLAUDE.md` : typage complet, ruff, docstrings sous les constantes et les champs de dataclass, un fichier par objet, tests en classes avec docstring et `# GIVEN / # WHEN / # THEN`, liens MDN et TanStack dans le front, `noqa` et `ignore` jamais nus.
- Branche `feat/9-https`. Chaque commit `type(module): description` **attend l'accord de l'auteur** (skill `commit`, une approbation = un commit).
- **Rien de réel dans le dépôt** : ni domaine (`<domaine>`, ou `marmotte.example` dans les tests), ni jeton, ni identifiant d'enregistrement, ni adresse publique. Le jeton n'apparaît dans aucun message, journal ou test.
- **Aucun test ne sort de la machine** : Infomaniak est remplacé par `httpx.MockTransport` ou un faux ; pytest-env pose `MARMOTTE_DNS_ZONE=` (vide). Aucun test n'attend vraiment : horloges injectées.
- La CI a **nginx 1.24**, le Pi 1.26 : seulement des directives que les deux connaissent. **HTTP/2 éteint**, pas de HSTS.
- Aucun `apt upgrade` sur le Pi (D71). `prepare-pi.sh` reste relançable : chaque étape vérifie avant d'agir et dit ce qu'elle a fait.
- Les règles du pare-feu ne touchent **jamais à SSH** et vivent dans leur propre table (`inet marmotte`) : celles de NetworkManager restent.
- Valeurs :

| Sujet | Valeurs |
|---|---|
| Nom | `NAME_POLL_S = 2.0`, `RETRY_FIRST_S = 5.0`, `RETRY_MAX_S = 60.0`, `SYNC_TIMEOUT_S = 15.0`, `NAME_FAILED_AFTER_S = 300.0`, `RECORD_TTL_S = 60`, `INFOMANIAK_TIMEOUT_S = 10.0` |
| Certificat | `CERTIFICATE_POLL_S = 600.0`, `CERTIFICATE_QUIET_S = 900.0`, `CERTIFICATE_TIMEOUT_S = 5.0`, `LATE_DIVISOR = 5`, `NOTICE_EVERY = timedelta(days=7)` |
| Notification du nom | `NAME_FAILED_TTL_S = 600` |
| nginx, par adresse | `/api/` : 10/s, réserve 60 ; écritures : 1/s, réserve 20 ; `/api/notifications/test` : 2/min, réserve 3 ; flux d'état : 10 |
| nginx, en tout | 2 processus, 1 024 connexions chacun ; corps 64 Ko ; en-têtes et corps en 10 s |
| nftables | 60 connexions TCP par adresse sur 80 et 443 ; IPv4 privées seulement ; `hoplimit` 1 en IPv6 sur 80, 443, 8555 |
| Front | `CLOSED_RETRY_MS = 3_000` |

## Review Focus

1. **Le réseau arrive après le démarrage, ou change en cours de route** : le nom est corrigé et go2rtc relancé, sans geste (tâche 5, `test_network_arriving_later_corrects_the_name_and_tells_the_change`).
2. **L'adresse IPv6 de la maison tourne** (confidentialité, plusieurs fois par jour) : ni appel à Infomaniak, ni relance de go2rtc qui couperait un live (tâche 5, `test_rotating_ipv6_at_home_does_nothing`).

*Amendé le 2026-12-22 (relecture finale, décision de l'auteur)* : au point 1, go2rtc n'est relancé que si l'IPv4 du Pi change.

*Amendé le 2026-12-22 (essai sur le Pi, au matin)* : vérifié. Une IPv6 ajoutée à la main sur `eth0`, sans relancer go2rtc, a son candidat TCP 8555 dans la réponse de go2rtc et accepte une connexion ; le live d'un invité après un vrai changement d'IPv6 seul n'a pas été rejoué.

3. **Le Pi démarre avec une heure fausse**, avant le début du certificat : certificat « inconnu », ni bandeau ni notification (tâche 3, `test_before_its_start_is_unknown`).
4. **Le web est arrêté, nginx tourne** : l'app dit « Le babyphone ne répond pas » et repart seule au retour (tâche 6, « counts a 502 or a 504 as unreachable », « reopens a closed source after 3 s »).
5. **L'enregistrement DNS manque, ou existe en double** : il est créé, ou ramené à un seul (tâche 5, `test_missing_record_is_created`, `test_extra_records_are_deleted`).

---

### Task 1: Essais à la main sur le Pi (avec l'auteur)

Rien d'autre ne commence avant : ces mesures décident de la moitié du lot.

*Amendé le 2026-12-15* : tant que le Pi n'est pas disponible, l'ordre devient 2 à 8, puis la partie écrite des tâches 9 et 10. La tâche 1, les essais sur le Pi des tâches 7 et 9 et la tâche 11 se font à son retour, **avant toute fusion** : une mesure qui contredit une hypothèse change le code concerné. Deux livrables de la tâche 1 sont créés plus tôt, là où ils servent : les réponses d'Infomaniak à la tâche 4 (d'après le code de son extension certbot, à confirmer par l'étape 2), les règles nftables à la tâche 7 (contrôlées par `nft -c` dans la CI).

**Files:**
- Create: `system/nftables/nftables.conf`, `backend/marmotte/naming/tests/fixtures/infomaniak/{records,created,error}.json`
- Modify: `docs/plans/resultats-tests-prealables.md` (section « Lot 7 »)

**Interfaces:**
- Produces : le fichier de règles, dont voici le contenu (il est court et chaque ligne compte pour la sécurité) :

```nft
#!/usr/sbin/nft -f
# Règles de Marmotte, dans leur propre table : celles de NetworkManager restent.
table inet marmotte
delete table inet marmotte

table inet marmotte {
    set tcp4 { type ipv4_addr; size 4096; flags dynamic; }
    set tcp6 { type ipv6_addr; size 4096; flags dynamic; }

    chain input {
        type filter hook input priority filter; policy accept;
        iif "lo" accept
        ip saddr != { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 } tcp dport { 80, 443, 8555 } drop
        ip saddr != { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 } udp dport 8555 drop
        tcp dport { 80, 443 } ct state new add @tcp4 { ip saddr ct count over 60 } reject with tcp reset
        tcp dport { 80, 443 } ct state new add @tcp6 { ip6 saddr ct count over 60 } reject with tcp reset
    }

    # Une réponse IPv6 ne passe aucun routeur : seul un appareil du même réseau la reçoit.
    chain output {
        type filter hook output priority mangle; policy accept;
        oif "lo" accept
        tcp sport { 80, 443, 8555 } ip6 hoplimit set 1
        udp sport 8555 ip6 hoplimit set 1
    }
}
```

- [ ] **Step 1: Préparer.** Web lancé comme au lot 5 (Uvicorn en HTTPS, port 8443), live vérifié. Relever le nom de la connexion de la maison (`nmcli connection show`). **Filet avant chaque changement de réseau** : `sudo systemd-run --on-active=20min nmcli connection up "<connexion de la maison>"`, pour que le Pi revienne seul si la session SSH est perdue. Les règles d'essai sont une copie hors du dépôt où `8443` s'ajoute à `443` : `sudo nft -c -f <copie>`, puis `sudo nft -f <copie>`. Expected : aucune erreur (`ct count` existe dans le noyau du Pi), SSH toujours ouvert.
- [ ] **Step 2: Infomaniak.** Sur le Pi, le jeton ne passe ni par la ligne de commande ni par l'historique :

```bash
api() { printf 'header = "Authorization: Bearer %s"\n' "$(sed -n 's/^dns_infomaniak_token *= *//p' ~/.config/marmotte/infomaniak.ini)" | curl -sS --max-time 15 -K - -H 'Content-Type: application/json' "$@"; }
api "https://api.infomaniak.com/2/zones/<domaine>.fr/records"
```

  Sur un enregistrement **d'essai** `essai-lot7` (A, TTL 60), jamais sur `sentinelle` : le créer (`POST`), le lire, le modifier (`PUT`), le supprimer (`DELETE`). Relever la forme des réponses, une éventuelle pagination, et la réponse à un jeton faux. Enregistrer les trois fichiers de `fixtures/infomaniak/` avec des valeurs inventées (`marmotte.example`, identifiants 1, 2, 3).
- [ ] **Step 3: Diffusion d'une correction.** Après un `PUT` sur `essai-lot7`, une boucle `dig +short` toutes les secondes sur le serveur de la zone, puis sur la box : noter les deux délais, trois fois.
- [ ] **Step 4: Reproduire l'entrée 22 du backlog, sur la box.** Live ouvert ; donner au Pi une autre adresse libre (`nmcli connection modify … ipv4.method manual …`, `connection up`), corriger le nom à la main, rouvrir le live. Expected : pas d'image en UDP. Puis `sudo systemctl restart go2rtc` et rouvrir. Expected : l'image revient. Remettre `ipv4.method auto`.
- [ ] **Step 5: Partage de connexion.** `sudo nmcli --ask device wifi connect "<nom du partage>"` (le mot de passe n'entre pas dans l'historique). Noter les adresses du Pi (`ip -br address`), la réponse à `getent ahostsv6 ipv4only.arpa`, `timedatectl`. Puis remplir ce tableau, pour **le téléphone qui partage**, un **iPad ou un Mac invité**, et l'Android si possible :

| Essai | L'app s'ouvre ? | Le live s'ouvre ? En combien de temps ? |
|---|---|---|
| `A` seul, go2rtc relancé sur ce réseau | | |
| `A` et `AAAA`, règles nftables chargées | | |
| `A` et `AAAA`, règles chargées, et `webrtc.candidates: ["172.20.10.x:8555"]` dans `/var/lib/go2rtc/go2rtc.yaml` (go2rtc relancé) | | |

- [ ] **Step 6: Attente d'un parent.** `AAAA` supprimé depuis plus d'une minute, ouvrir l'app en 4G (échec attendu), créer `AAAA`, relancer l'essai toutes les 10 s : noter le délai.
- [ ] **Step 7: Décider avec l'auteur**, d'après les mesures :

| Résultat | Conséquence |
|---|---|
| L'app s'ouvre partout avec `A` seul | Retirer du plan : `AAAA`, DNS64 (tâche 5) et `hoplimit` |
| L'app ne s'ouvre chez un invité qu'avec `AAAA` | Plan inchangé |
| La règle d'un seul saut bloque un invité | Arrêt : choisir une autre protection IPv6 |
| Le live s'ouvre sans `candidates` (par IPv6) | Garder quand même l'ajout du relais (tâche 2) : un opérateur en IPv4 seul n'aurait pas ce secours |
| Le live ne s'ouvre dans aucun cas | Arrêt : `tcpdump` sur 8555, revoir la tâche 2 |
| L'étape 6 dépasse 2 minutes | Décider d'un `AAAA` permanent |
| Diffusion (étape 3) de plus de 18 s | L'alarme sonnera à un changement d'adresse : l'écrire dans la doc |

- [ ] **Step 8: Tout remettre en place** (règles d'essai, `essai-lot7`, `AAAA`, `go2rtc.yaml` par `just prepare-pi`, nom), noter les résultats. **Commit** (accord de l'auteur) : `docs(docs): record the hand trials of lot 7`

---

### Task 2: Le live après un changement de réseau

**Files:**
- Create: `backend/marmotte/common/local_address.py`, `backend/marmotte/base/tests/test_local_address.py`, `backend/marmotte/live/utils/candidates.py`, `backend/marmotte/live/tests/test_candidates.py`
- Modify: `backend/marmotte/live/utils/go2rtc.py`, `backend/marmotte/live/utils/relay.py`, `backend/marmotte/live/tests/{fakes,test_go2rtc,test_relay,test_go2rtc_config}.py`, `system/go2rtc/{go2rtc.yaml,go2rtc.dev.yaml,go2rtc.service}`

**Interfaces:**
- Produces :
  - `local_address.py` (sans Django) : `LOCAL_NETWORKS: tuple[IPv4Network, ...]` (les trois plages privées) ; `read_ipv4(source_address: SourceAddress = _source_address) -> str | None` ; `read_ipv6(source_address: SourceAddress = _source_address) -> str | None` ; `type SourceAddress = Callable[[socket.AddressFamily], str]`. `_source_address` « connecte » un socket UDP à `192.0.2.1` ou `2001:db8::1` (adresses de documentation, port 9) et lit `getsockname()` : aucun paquet ne part. `OSError` → `None`. IPv4 hors de `LOCAL_NETWORKS` → `None` ; IPv6 hors de `2000::/3` → `None`.
  - `Go2rtcApi.restart() -> None` : `POST /api/exit?code=0`. go2rtc s'arrête sans répondre : `Go2rtcUnavailable` est le résultat normal et ne sort pas ; `Go2rtcRefused` sort. `FakeGo2rtc.restarts: int`.
  - `candidates.py` : `WEBRTC_PORT = 8555` ; `DROPPED_NETWORK = IPv4Network("172.16.0.0/12")` ; `with_dropped_candidate(sdp: str, ipv4: str | None) -> str`.
  - `relay_offer(api, sdp, *, timeout_s=…, read_address: Callable[[], str | None] = read_ipv4) -> RelayAnswer` : `sdp` passe par `with_dropped_candidate`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestReadIpv4` : `test_keeps_local_addresses` (`192.168.1.20`, `10.0.0.5`, `172.20.10.5`) ; `test_refuses_other_addresses` (`192.0.0.2`, `100.64.0.1`, `169.254.1.1`, `203.0.113.5` → `None`) ; `test_no_route_is_none`. `TestReadIpv6` : `2001:db8::5` gardée ; `fd00::1`, `fe80::1`, `64:ff9b::1` → `None`.
  - `TestWithDroppedCandidate`, sur un SDP à deux sections : `test_adds_the_address_go2rtc_drops` : pour `172.20.10.5`, la **première** section `m=` finit par ces deux lignes, et le reste ne change pas ; `test_other_networks_are_left_alone` (`192.168.1.20`, `None` : SDP identique) ; `test_address_already_there_is_not_repeated` ; `test_keeps_crlf`.

    ```
    a=candidate:1 1 udp 2130706431 172.20.10.5 8555 typ host
    a=candidate:2 1 tcp 1671430143 172.20.10.5 8555 typ host tcptype passive
    ```
  - `TestGo2rtcClient` : `test_restart_posts_exit` (méthode, chemin, `code=0`) ; `test_restart_ignores_the_cut_connection` (`httpx.RemoteProtocolError`) ; `test_restart_refused_raises` (404).
  - `TestRelayOffer.test_answer_carries_the_dropped_address`.
  - `TestGo2rtcConfig` : `/api/exit` s'ajoute aux chemins permis ; `webrtc.listen` reste `":8555"`.
- [ ] **Step 2: Vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/live marmotte/base -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.** `go2rtc.service` : `After=network-online.target sound.target` et `Wants=network-online.target` (go2rtc n'écoute que les adresses présentes à son démarrage). Le commentaire de `DROPPED_NETWORK` dit pourquoi, avec le lien de l'issue `AlexxIT/go2rtc#1859`.
- [ ] **Step 4: Tests et contrôles** — Run: `cd backend && uv run pytest -m "not hardware and not model and not bench" && uv run ruff check && uv run ruff format --check && uv run pyright` ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(live): announce the address that go2rtc drops and allow its restart`

---

### Task 3: L'état du certificat

**Files:**
- Create: `backend/marmotte/common/watch_task.py` (déplacé de `live/utils/`), `backend/marmotte/naming/{__init__,apps}.py`, `backend/marmotte/naming/utils/{__init__,certificate}.py`, `backend/marmotte/naming/tests/{__init__,test_certificate}.py`, `backend/marmotte/notifications/migrations/0003_alter_notification_kind.py` (générée)
- Modify: `backend/marmotte/settings/django/apps.py`, `backend/marmotte/status/{runtime.py,schemas/state.py,schemas/__init__.py,utils/state.py,utils/loop_task.py}`, `backend/marmotte/live/utils/camera_watch.py`, `backend/marmotte/common/{enums,simulation}.py`, `backend/marmotte/base/management/commands/simulate.py`, `backend/marmotte/notifications/utils/texts.py`, les tests de ces fichiers (`live/tests/test_watch_task.py` passe dans `base/tests/`), `frontend/openapi.json`, `frontend/src/api/generated/`, `frontend/src/test/stateFixture.ts`, `frontend/e2e/fakeBabyphone.ts`

**Interfaces:**
- Produces :
  - `watch_task.py` (sans Django) : `HeldLock` inchangé ; `class Watcher(Protocol)` : `name: str`, `every_s: float`, `async tick() -> None`, `forget() -> None`, `async aclose() -> None` ; `run_watcher(watcher: Watcher, lock: HeldLock, stop: asyncio.Event, *, every_s: float | None = None) -> None` (règles de `run_camera_watcher`, journal « A round of the <name> failed »). `CameraWatcher` gagne `name = "camera watcher"` et `every_s = CAMERA_POLL_S`.
  - `loop_task.py` : une tâche par surveillant présent dans le runtime (`camera_watcher`, `certificate_watcher`, puis `name_watcher` à la tâche 5) ; l'arrêt les attend toutes, puis appelle chaque `aclose()`, même si l'un d'eux échoue.
  - `certificate.py` :
    - `Certificate(not_before: datetime, not_after: datetime)` et `CertificateStatus(expires_in_days: int | None = None, renewal_late: bool = False)`, dataclasses figées ;
    - `judge_certificate(certificate: Certificate | None, now: datetime) -> CertificateStatus` ;
    - `async read_served_certificate(host: str, port: int = 443) -> Certificate | None` : connexion TLS à `127.0.0.1` avec `server_hostname=host`, **sans vérification** (un certificat expiré doit se lire), certificat en DER lu par `cryptography` ; toute erreur ou `CERTIFICATE_TIMEOUT_S` → `None` ;
    - `read_simulated_certificate(run_dir: Path, now: datetime) -> Certificate | None` : 64 jours de durée, fin dans `certificate_days` jours ;
    - `notify_certificate(kind: NotificationKind, now: datetime) -> bool` : `False` si une notification de ce type a été créée depuis moins de `NOTICE_EVERY` (lue dans la file, qui la garde 7 jours : un redémarrage n'y change rien), sinon `enqueue` et `True`, dans une transaction ;
    - `CertificateWatcher(read: Callable[[], Awaitable[Certificate | None]], boot_clock: BootClock, *, now: Callable[[], datetime] = timezone.now, quiet_s: float = CERTIFICATE_QUIET_S, every_s: float = CERTIFICATE_POLL_S)`, avec `status() -> CertificateStatus`.
  - `WebRuntime.certificate_watcher: CertificateWatcher | None = None` : créé en simulation (`quiet_s=0`, `every_s=1.0`), ou si `APP_URL` est en `https` (nom et port lus dans l'adresse). `StateOut.certificate: CertificateOut` (`expires_in_days: int | None`, `renewal_late: bool`), valeurs par défaut sans surveillant.
  - `NotificationKind` : `CERTIFICATE_LATE = "certificate_late"`, `CERTIFICATE_EXPIRED = "certificate_expired"`, `NAME_NOT_UPDATED = "name_not_updated"`. Textes :

| Type | Titre | Texte | Urgence, durée |
|---|---|---|---|
| `CERTIFICATE_LATE` | Certificat bientôt expiré | Laisse le babyphone branché sur un réseau qui a internet | normale, 1 jour |
| `CERTIFICATE_EXPIRED` | Le certificat du babyphone a expiré | L'app ne peut plus s'y connecter | haute, 1 jour |
| `NAME_NOT_UPDATED` | Babyphone difficile à joindre | Son adresse a changé et n'a pas pu être mise à jour | haute, `NAME_FAILED_TTL_S` |

  - `SimulationState.certificate_days: int | None = None` (dernier champ ; absent d'un ancien fichier : `None`, sans nouveau démarrage) ; `simulate certificate <jours>` (entier ≥ 0) et `simulate certificate none`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestJudgeCertificate` : `test_late_below_a_fifth_of_the_lifetime` (90 jours : 19 restants → non, 17 → oui ; 64 : 13 → non, 12 → oui ; 45 : 10 → non, 8 → oui) ; `test_none_is_unknown` ; `test_before_its_start_is_unknown` ; `test_expired_is_zero_days_and_late`.
  - `TestReadServedCertificate` (petit serveur TLS local, certificat auto-signé **expiré**) : `test_reads_an_expired_certificate` ; `test_nothing_listening_is_none` ; `test_silent_server_is_none` (délai réduit).
  - `TestCertificateWatcher` : `test_quiet_for_15_minutes_after_the_boot` (`uptime_s=899` : jours donnés, `renewal_late` faux, aucune notification ; `900` : les deux) ; `test_one_notice_a_week` (2ᵉ tour, puis 2ᵉ surveillant neuf : toujours 1 ; 7 jours plus tard : 2) ; `test_expired_is_told_even_after_a_late_notice` ; `test_forget_is_unknown`.
  - `TestRunWatcher` : les tests déplacés, plus `test_uses_the_period_of_the_watcher`. `TestWebLoopTask.test_every_watcher_is_closed_even_if_one_fails`.
  - `TestState.test_certificate_of_the_watcher`, `test_certificate_unknown_without_watcher` ; `TestSimulation.test_file_without_certificate_keeps_its_boot` ; `TestSimulateCommand.test_certificate` (`5`, `none`, `-1` refusé) ; textes des trois types.
- [ ] **Step 2: Vérifier l'échec** — commande de la tâche 2 ; Expected: FAIL.
- [ ] **Step 3: Implémenter**, puis `uv run python manage.py makemigrations notifications` et `migrate` sur la base de développement.
- [ ] **Step 4: Client de l'app** — Run: `just api` ; ajouter `certificate: { expires_in_days: 60, renewal_late: false }` à `stateFixture.ts` et au faux babyphone ; `cd frontend && npm run typecheck && npx vitest --run` ; Expected: tout passe.
- [ ] **Step 5: Tests et contrôles** (tâche 2) ; Expected: tout passe.
- [ ] **Step 6: Commit** (accord de l'auteur) — `feat(naming): watch the served certificate and tell when it is late`

---

### Task 4: Client de l'API d'Infomaniak

**Files:**
- Create: `backend/marmotte/naming/utils/infomaniak.py`, `backend/marmotte/naming/tests/{fakes,test_infomaniak,test_settings}.py`, `backend/marmotte/naming/tests/fixtures/infomaniak/{records,created,error}.json`, `backend/marmotte/settings/project/naming.py`
- Modify: `backend/marmotte/settings/base.py`, `backend/pyproject.toml` (pytest-env : `MARMOTTE_DNS_ZONE=`, `MARMOTTE_DNS_CREDENTIALS=`), `backend/.env.example`

**Interfaces:**
- Consumes: la forme des réponses, lue dans le code de `certbot-dns-infomaniak` (à confirmer par la tâche 1 ; si elle diffère, la mesure a raison) : `{"result": "success", "data": …}`, où `data` est la liste des enregistrements (`id`, `source`, `type`, `ttl`, `target`) pour `GET /2/zones/{zone}/records`, et l'enregistrement créé pour `POST` ; `{"result": "error", "error": {"code": "not_authorized", "description": "…"}}` pour un refus. Une réponse dont `result` n'est pas `success` est un refus, même en 200. Valeurs des fichiers inventées (`marmotte.example`, identifiants 1, 2, 3).
- Produces :
  - Réglages : `DNS_ZONE: str` (`MARMOTTE_DNS_ZONE`, défaut vide) ; `DNS_CREDENTIALS: Path` (`MARMOTTE_DNS_CREDENTIALS`, défaut `~/.config/marmotte/infomaniak.ini`, `~` développé). Une zone qui n'est pas la fin du nom de `APP_URL` arrête le démarrage (`ImproperlyConfigured`, les deux valeurs dans le message). *Amendé le 2026-12-20* : le nom doit être un **sous-nom** de la zone (`sentinelle.<domaine>.fr` pour `<domaine>.fr`) ; la zone elle-même (l'apex) est refusée, pour que les enregistrements du domaine ne soient jamais touchés.
  - `type RecordType = Literal["A", "AAAA"]` ; `DnsRecord(id: int, type: RecordType, target: str, ttl: int)` ; `DnsUnavailable(Exception)` (réseau, délai, réponse illisible, jeton introuvable) ; `DnsRefused(Exception)` (`status: int`).
  - `DnsApi` (Protocol) : `async records(source: str) -> list[DnsRecord]` (seulement `A` et `AAAA` de ce nom), `async create(source: str, type: RecordType, target: str) -> None`, `async update(record_id: int, target: str) -> None`, `async delete(record_id: int) -> None`, `async aclose() -> None`.
  - `InfomaniakClient(zone: str, credentials: Path, *, transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = INFOMANIAK_TIMEOUT_S)`, qui suit `DnsApi`. Le jeton est relu à chaque appel (`read_token(path: Path) -> str`) : un fichier corrigé suffit. `trust_env=False`.
  - `FakeDns` : enregistrements en mémoire, `error: Exception | None`, `calls: list[tuple[str, ...]]`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestInfomaniakClient` : `test_keeps_the_records_of_the_name` (`source` et `type`) ; `test_update_puts_target_and_ttl` (`PUT /2/zones/marmotte.example/records/1`, `{"ttl": 60, "target": "192.168.1.20"}`) ; `test_create_posts_the_record` ; `test_delete` ; `test_refused_token` (`DnsRefused`, `status == 401`) ; `test_timeout_is_unavailable` ; `test_unreadable_answer_is_unavailable` ; `test_missing_credentials_are_unavailable` ; `test_token_never_in_an_error` (chaque erreur ci-dessus : jeton absent de `str` et de `repr`, cause comprise).
  - `TestNamingSettings` (sous-processus, comme `live/tests/test_settings.py`) : zone vide par défaut ; `~` développé ; zone étrangère à `APP_URL` refusée.
- [ ] **Step 2: Vérifier l'échec** (tâche 2) ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Tests et contrôles** (tâche 2) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(naming): add a client of the Infomaniak DNS API`

---

### Task 5: `NameWatcher`

**Files:**
- Create: `backend/marmotte/naming/utils/{name_watch,dns64}.py`, `backend/marmotte/naming/tests/{test_name_watch,test_dns64}.py`
- Modify: `backend/marmotte/status/runtime.py`, `backend/marmotte/status/utils/loop_task.py`, `backend/marmotte/status/tests/{test_runtime,test_loop_task}.py`

**Interfaces:**
- Consumes: `Watcher`, `run_watcher` (tâche 3) ; `read_ipv4`, `read_ipv6`, `Go2rtcApi.restart` (tâche 2) ; `DnsApi`, `FakeDns` (tâche 4) ; `NotificationKind.NAME_NOT_UPDATED`.
- Produces :
  - `async has_dns64() -> bool` : une adresse IPv6 pour `ipv4only.arpa` (`loop.getaddrinfo`, `AF_INET6`) → vrai ; nom sans adresse (`EAI_NONAME`, `EAI_NODATA`) → faux ; toute autre erreur sort (`OSError`).
  - `NameWatcher(dns: DnsApi, source: str, *, on_change: Callable[[], Awaitable[None]], notify: Callable[[], Awaitable[None]], ipv4: Callable[[], str | None] = read_ipv4, ipv6: Callable[[], str | None] = read_ipv6, dns64: Callable[[], Awaitable[bool]] = has_dns64, monotonic: Callable[[], float] = time.monotonic)`, qui suit `Watcher` (`name = "name watcher"`, `every_s = NAME_POLL_S`).
  - `WebRuntime.name_watcher: NameWatcher | None = None`, créé si `DNS_ZONE` n'est pas vide et hors simulation ; `on_change` = `go2rtc.restart`, `notify` = `enqueue(NAME_NOT_UPDATED, …)` dans un fil.

Le tour, que les signatures ne déterminent pas :

```text
réseau  = (ipv4, les 64 premiers bits de ipv6, ipv6 entière si le dernier DNS64 connu est vrai)
1. réseau différent de la lecture d'avant, ou sans aucune adresse : le retenir, fin du tour.
2. réseau différent du réseau confirmé : il devient le confirmé, à synchroniser tout de suite.
   Sauf si c'est celui du tout premier tour : on_change() (une erreur est journalisée, rien de plus).
3. à synchroniser, et l'heure du prochain essai est passée :
   d64 = dns64() ; enregistrements voulus : A = ipv4 (None : ne pas y toucher), AAAA = ipv6 si d64, sinon aucun.
   Pour chaque type : absent → create ; le premier diffère (adresse ou TTL) → update ; les suivants → delete.
   Le tout en SYNC_TIMEOUT_S au plus. Réussi : incident clos, et le réseau confirmé est recalculé avec d64
   (apprendre que le réseau a un DNS64 n'est pas un changement de réseau). Échoué : prochain essai après 5, 10, 20, 40, puis 60 s.
4. échecs d'affilée depuis NAME_FAILED_AFTER_S, incident pas encore dit : notify(), une fois.
```

*Amendé le 2026-12-22 (relecture finale)* : l'`AAAA` est écrit avec l'IPv6 si le réseau a un DNS64, laissé tel quel si elle n'est pas encore là (elle arrive souvent quelques secondes après l'IPv4) ; supprimé sans DNS64.

*Amendé le 2026-12-22 (relecture finale, décision de l'auteur)* : au point 2 du tour, `on_change()` n'est appelé que si le nouveau réseau confirmé a une IPv4 différente de celle du précédent.

- [ ] **Step 1: Écrire les tests qui échouent** (`FakeDns`, horloge et adresses injectées, `asyncio.run`)
  - Nom : `test_first_network_is_checked_once` (nom déjà juste : une lecture, aucune écriture, `on_change` pas appelé) ; `test_address_read_once_is_ignored` ; `test_new_address_is_written_after_two_readings` ; `test_network_arriving_later_corrects_the_name_and_tells_the_change` ; `test_missing_record_is_created` ; `test_extra_records_are_deleted` ; `test_nothing_goes_out_while_the_address_stays` (100 tours : 1 lecture) ; `test_no_address_asks_nothing`.
  - DNS64 : `test_dns64_publishes_the_ipv6` ; `test_learning_dns64_is_not_a_change` (`on_change` pas rappelé) ; `test_aaaa_is_removed_without_dns64` ; `test_ipv6_arriving_after_ipv4_is_published` ; `test_rotating_ipv6_at_home_does_nothing` (même préfixe, pas de DNS64 : ni appel, ni `on_change`) ; `test_dns64_failure_is_a_failure` (aucune écriture, nouvel essai).
  - Échecs : `test_retries_later_and_later` (5, 10, 20, 40, 60, 60) ; `test_new_network_is_tried_at_once` ; `test_told_once_after_5_minutes` (299 s : rien ; 300 s : une ; 900 s : toujours une) ; `test_told_again_for_a_new_incident` ; `test_slow_api_is_a_failure` ; `test_failed_restart_does_not_stop_the_name` ; `test_forget_starts_over`.
  - `TestHasDns64` : les trois issues. `TestRuntime` : pas de surveillant sans zone, ni en simulation.
- [ ] **Step 2: Vérifier l'échec** (tâche 2) ; Expected: FAIL.
- [ ] **Step 3: Implémenter.** Le journal dit l'ancienne et la nouvelle adresse **locale** (INFO), l'échec une fois par minute, jamais le jeton.
- [ ] **Step 4: Tests et contrôles** (tâche 2) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(naming): keep the name on the address of the Pi`

---

### Task 6: L'app

**Files:**
- Create: `frontend/src/components/certificateText.ts`, `frontend/src/components/certificateText.test.ts`
- Modify: `frontend/src/api/{client,refusals}.ts`, `frontend/src/state/stateStream.ts`, `frontend/src/components/StatusScreen.tsx`, leurs tests

**Interfaces:**
- Consumes: `StateOut.certificate` (tâche 3).
- Produces :
  - `class GatewayError extends Error { readonly status: number }` ; `refusalInterceptor` la rend pour un statut **502 ou 504**, avant de regarder le corps ; `isUnreachable` la compte comme sans réponse.
  - `refusalText("too_many_requests")` → « Trop de demandes, réessaie dans quelques secondes. » (constante à côté de `NOT_FOUND_CODE` : c'est nginx qui répond, pas l'API).
  - `EventSourceLike` gagne `readonly readyState: number` ; `CLOSED_RETRY_MS = 3_000`. Dans `#checkSilence`, une source **fermée** (`readyState` 2) ouverte depuis au moins 3 s est remplacée, sans toucher à `#silenceFrom` ni au statut : le silence de 20 s se compte toujours depuis le dernier message.
  - `certificateText(days: number): string` : « Le certificat du babyphone expire dans N jours. Laisse-le branché sur un réseau qui a internet. » ; 1 → « dans 1 jour » ; 0 → « expire aujourd'hui ». `CertificateAlert` dans `StatusScreen` quand `renewal_late`, même section que `NoRecipientAlert`, `aria-label="Certificat"`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `client.test.ts` : « counts a 502 or a 504 as unreachable » (corps : une page HTML) ; un 503 au format `ErrorOut` reste un `ApiRefusal`. `failureText.test.ts` : un 502 donne « Le babyphone ne répond pas. », un 429 son texte.
  - `stateStream.test.ts` : « reopens a closed source after 3 s » (`fail()` : 1 source à 2 s, 2 à 3 s, 3 à 6 s) ; `silent` arrive toujours à 20 s ; une source en `CONNECTING` n'est pas remplacée avant 20 s.
  - `certificateText.test.ts` : 13, 1, 0. `StatusScreen.test.tsx` : alerte présente avec `renewal_late: true`, absente sinon. `opening.test.ts` : un 502 à l'ouverture mène au même écran qu'un babyphone muet.
- [ ] **Step 2: Vérifier l'échec** — Run: `cd frontend && npx vitest --run` ; Expected: FAIL.
- [ ] **Step 3: Implémenter**, avec les liens MDN (`EventSource/readyState`).
- [ ] **Step 4: Contrôles** — Run: `cd frontend && npm run lint && npm run typecheck && npm run format:check && npx vitest --run && npm run build && npm run e2e` ; Expected: tout passe.
- [ ] **Step 5: Essai sur le PC** : `simulate certificate 5` montre l'alerte, `simulate certificate 40` l'enlève, sans recharger.
- [ ] **Step 6: Commit** (accord de l'auteur) — `feat(frontend): show a late certificate and recover from a stopped web service`

---

### Task 7: nginx

**Files:**
- Create: `system/nginx/nginx.conf`, `system/nftables/nftables.conf` (contenu exact : tâche 1, « Interfaces »), `backend/marmotte/naming/tests/{nginx_site,test_nginx}.py`
- Modify: `.github/workflows/ci.yml`, `frontend/vite.config.ts` (`preview.headers`)

**Interfaces:**
- Consumes: le tableau des adresses et celui des mesures du design.
- Produces : `nginx.conf`, fichier **complet** (il remplace `/etc/nginx/nginx.conf`, `sites-enabled` n'est pas inclus), avec deux champs à remplir : `@SERVER_NAME@` et `@CERT_DIR@`. Choix qui ne se devinent pas :

| Besoin | Moyen |
|---|---|
| Cache et en-têtes par adresse | `map $uri $cache_control` et `map $uri $csp`, puis des `add_header` **au niveau du serveur** (un `add_header` dans une `location` efface ceux du dessus ; une valeur vide n'écrit rien). Vide pour `/api/`, `/push-test/`, `/live-test/` |
| Écritures seulement | `map $request_method $write_key` : `$binary_remote_addr` pour `POST` et `PATCH`, vide sinon (clé vide = pas comptée) |
| Refus lisible par l'app | `limit_req_status 429`, `limit_conn_status 429`, `error_page 429 @too_many`, qui rend `{"detail": "Too many requests.", "code": "too_many_requests"}` en JSON |
| Réserves sans attente | `limit_req … burst=… nodelay` |
| Flux d'état | `location = /api/state/events` : `proxy_buffering off`, `proxy_read_timeout 60s`, `limit_conn streams 10` |
| Adresse du téléphone | `X-Forwarded-For $remote_addr` (**remplacé**, jamais complété : un client ne choisit pas son adresse), `X-Forwarded-Proto https`, `Host $host`. Uvicorn les croit sans réglage quand ils viennent de `127.0.0.1` |
| Manifeste | `types { application/manifest+json webmanifest; }` en plus de `mime.types`, qui ne le connaît pas |
| Usure de la carte SD | `access_log off`, erreurs au niveau `warn` |

  `Content-Security-Policy` : `default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`. La même dans `preview.headers` : les parcours Playwright tournent ainsi sous cette règle, WebKit compris.

- [ ] **Step 1: Écrire l'outil de test** `nginx_site.py` : remplit le fichier du dépôt pour un essai sans root (ports libres, dossiers temporaires, faux web, `user` et `pid`), chaque remplacement échouant si le texte cherché manque ; lance `nginx`, attend le port, l'arrête. Faux web : `ThreadingHTTPServer` qui renvoie chemin, méthode et en-têtes reçus, et un flux d'état qui attend un `threading.Event` entre deux messages. `needs_nginx` saute sans nginx ou hors de Linux, **mais jamais quand `CI` est défini**.
- [ ] **Step 2: Écrire les tests qui échouent** (un seul nginx pour le fichier ; chaque test de limite parle depuis sa propre adresse `127.0.0.x`, par `httpx.HTTPTransport(local_address=…)`)
  - `TestAddresses` : `test_http_goes_to_https` (301, chemin gardé) ; `test_unknown_name_gets_nothing` (80 : connexion fermée ; 443 : négociation refusée) ; `test_asset_is_kept_a_year` ; `test_missing_asset_is_404_without_cache` ; `test_app_route_gives_the_page` (`/live`, `/setup` : 200, `no-cache`) ; `test_service_worker_and_manifest` (`no-cache`, types MIME) ; `test_path_outside_the_folder` (`/../`, `/%2e%2e/` : jamais un fichier extérieur) ; `test_api_docs_are_closed` ; `test_api_and_test_pages_reach_the_web`.
  - `TestStream.test_message_arrives_before_the_next_one` ; `test_eleventh_stream_is_refused` (429) ; `test_place_comes_back_when_a_stream_closes`.
  - `TestHeaders` : `test_csp_on_pages_only` ; `test_security_headers` (`X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`) ; `test_csp_is_the_one_of_the_preview` (le texte est dans `vite.config.ts`) ; `test_forged_forwarded_for_is_replaced` ; `test_no_version_and_no_hsts`.
  - `TestLimits` : `test_burst_is_refused_with_a_code` (100 lectures d'affilée : les 61 premières passent, au moins un 429 au bon format) ; `test_writes_have_their_own_limit` ; `test_push_test_limit` (4 passent, la 5ᵉ non) ; `test_large_body_is_413` ; `test_delete_is_405` ; `test_four_first_visits_from_one_address_pass` (4 fois en même temps : tous les fichiers du `dist` d'essai, l'état, le flux, l'abonnement, le test, le test du micro, la Sieste : aucun 429) ; `test_a_visitor_passes_while_another_address_floods`.
  - `test_web_stopped_is_502`.
- [ ] **Step 3: CI.** Dans le job `backend`, avant pytest : `sudo apt-get install -y --no-install-recommends nginx nftables`, puis `sudo nft -c -f ../system/nftables/nftables.conf`.
- [ ] **Step 4: Écrire `nginx.conf`** et `preview.headers`. Sur le Mac, les tests sont sautés : ils se lancent **sur le Pi** (`uv run pytest marmotte/naming/tests/test_nginx.py -v`, nginx installé par `sudo apt-get install --no-upgrade nginx`, puis `sudo systemctl stop nginx`) et dans la CI. Expected: tout passe, aucun sauté.
- [ ] **Step 5: Contrôles du back et du front** (tâches 2 et 6) ; Expected: tout passe, e2e compris.
- [ ] **Step 6: Commit** (accord de l'auteur) — `feat(system): serve the app with nginx and limit abuse`

---

### Task 8: Retrait de `webapp`

**Files:**
- Delete: `backend/marmotte/webapp/`, `backend/marmotte/settings/project/webapp.py`
- Modify: `backend/marmotte/urls.py`, `backend/marmotte/settings/{base.py,django/apps.py,project/notifications.py}` (docstrings : port), `backend/pyproject.toml` (`MARMOTTE_FRONTEND_DIR`), `backend/.env.example`, `justfile` (`deploy`), `frontend/vite.config.ts` (commentaires)

**Interfaces:**
- Produces : `just deploy` envoie `frontend/dist/` dans `<hôte>:/srv/marmotte/frontend/` (`rsync -a --delete --chmod=D755,F644`) et s'arrête **avant de construire** si ce dossier n'est pas modifiable, avec « lancer d'abord `just prepare-pi` ». Sur le PC, l'app construite s'essaie par `npm run preview` ; `MARMOTTE_APP_URL=http://localhost:4173`.

- [ ] **Step 1: Test** `TestUrls.test_the_web_serves_no_page` (`GET /` et `/live` : 404) ; Run ; Expected: FAIL.
- [ ] **Step 2: Retirer** le module, le réglage et leurs tests ; `grep -rn "webapp\|FRONTEND_DIR" backend justfile .github frontend/vite.config.ts` ; Expected: rien.
- [ ] **Step 3: Contrôles** (tâche 2) ; `uv run python manage.py makemigrations --check --dry-run` ; `just api` ne change rien ; Expected: tout passe.
- [ ] **Step 4: Essai sur le PC** : `just web`, `npm run build`, `npm run preview` ; dans le navigateur, sur `http://localhost:4173` : installation du service worker, abonnement, « Envoyer un test », clic sur la notification. Expected: la notification arrive et ouvre `http://localhost:4173`.
- [ ] **Step 5: Commit** (accord de l'auteur) — `refactor(backend): remove the webapp module now that nginx serves the app`

---

### Task 9: Préparation du Pi

**Files:**
- Create: `system/certbot/marmotte-certbot.{service,timer}`, `system/sysctl/60-marmotte.conf` (`net.ipv4.tcp_retries2 = 8`)
- Modify: `system/prepare-pi.sh`, `justfile` (commentaire de `prepare-pi`)

**Interfaces:**
- Consumes: `nginx.conf` (tâche 7), `nftables.conf` (tâche 1), `go2rtc.service` (tâche 2).
- Produces : étapes ajoutées à `prepare-pi.sh`, après celles d'aujourd'hui. L'utilisateur est `$SUDO_USER` (refus s'il est vide ou `root`), son dossier vient de `getent passwd`.
  1. **paquets** : `nginx` et `nftables`, `apt-get install --no-upgrade`.
  2. **dossier de l'app** : `/srv/marmotte/frontend`, à l'utilisateur, 0755.
  3. **sysctl** : fichier copié, `sysctl --load` si changé.
  4. **pare-feu** : `nft -c -f` avant de remplacer `/etc/nftables.conf` (ancien gardé une fois en `.bak`), service `nftables` activé et rechargé.
  5. **certbot** : `uv tool install "certbot==5.10.0" --with "certbot-dns-infomaniak==0.3.3"`, lancé comme l'utilisateur.
  6. **minuterie** : unités remplies (`@USER@`, `@HOME@`), installées ; `enable --now` du `.timer`.
  7. **nginx** : `MARMOTTE_APP_URL` lue dans le `.env` du Pi (cette seule ligne, par `sed -n`) ; variable absente, ou adresse avec un port : étape sautée en disant quoi écrire. Certificat absent : sautée en renvoyant au runbook. Sinon, configuration remplie dans un fichier temporaire, `nginx -t -c` dessus, **puis** copie (ancienne en `.bak`), `enable`, `reload` ou démarrage. Un fichier refusé laisse l'ancien en service.
- Unités :

```ini
# marmotte-certbot.service
[Unit]
Description=Renouvellement du certificat du babyphone Marmotte
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=@USER@
ExecStart=@HOME@/.local/bin/certbot renew --config-dir @HOME@/.config/marmotte/letsencrypt --work-dir @HOME@/.config/marmotte/letsencrypt-work --logs-dir @HOME@/.config/marmotte/letsencrypt-logs --no-random-sleep-on-renew --deploy-hook "touch @HOME@/.config/marmotte/nginx-reload"
# « + » : en root. Le témoin n'existe que si le certificat a changé, et reste si nginx refuse de se recharger.
ExecStartPost=+/bin/sh -c 'if [ -e @HOME@/.config/marmotte/nginx-reload ]; then systemctl reload nginx && rm -f @HOME@/.config/marmotte/nginx-reload; fi'
# Un Pi branché avant que le réseau soit là : nouvel essai, sans attendre 12 h.
Restart=on-failure
RestartSec=15min

# marmotte-certbot.timer
[Unit]
Description=Essai de renouvellement au démarrage, puis deux fois par jour

[Timer]
OnBootSec=2min
OnUnitActiveSec=12h

[Install]
WantedBy=timers.target
```

- [ ] **Step 1: Écrire** les fichiers et le script. Run: `uvx pre-commit run --all-files` ; Expected: shellcheck sans remarque.
- [ ] **Step 2: Sur le Pi (avec l'auteur).** `.env` : `MARMOTTE_APP_URL` sans port, `MARMOTTE_DNS_ZONE`. `just prepare-pi` deux fois : le second passage ne change rien. Avant de fermer la session SSH, **en ouvrir une seconde** pour vérifier que le pare-feu la laisse entrer.
- [ ] **Step 3: Contrôles sur le Pi** :

| Commande | Attendu |
|---|---|
| `sudo ss -tlnp` | 80 et 443 à nginx, 8555 à go2rtc, 8000 sur `127.0.0.1` seulement |
| `sudo systemctl start marmotte-certbot` puis `journalctl -u marmotte-certbot` | « not yet due for renewal », nginx pas rechargé |
| `curl --max-time 5 http://<IP du Pi>/`, depuis le PC | connexion fermée sans réponse |
| depuis le PC, 70 connexions TCP ouvertes sur 443 et gardées | 60 acceptées, les autres refusées ; SSH et un autre appareil pas gênés |
| `(printf 'GET / HTTP/1.1\r\n'; sleep 15) \| openssl s_client -quiet -connect <nom>:443 -servername <nom>` | coupée par nginx vers 10 s |
| `.env` sans `MARMOTTE_APP_URL`, `just prepare-pi` | étape nginx sautée avec son explication, le reste fait |

- [ ] **Step 4: Commit** (accord de l'auteur) — `feat(system): prepare nginx, the firewall and the certificate renewal`

---

### Task 10: Documentation

**Files:**
- Create: `docs/features/nom-et-https.md` (skill `write-doc`), `docs/runbooks/tester-le-nom-et-le-https.md`
- Modify: `docs/features/{app,live,notifications,modes-et-etat}.md` ; les trois runbooks existants ; `docs/technique/choix-techniques-et-architecture.md` (§ 6.3, 11, 16.2, 17, 21, mentions datées) ; `docs/fonctionnel/specs-fonctionnelles.md` ; `docs/plans/2026-11-19-plan-directeur-v1.md` (§ 3 ; heure affichée au lot 10) ; `CLAUDE.md` ; `backend/README.md` ; `frontend/README.md` ; `docs/backlog.md` (local : entrées 13, 22, 27)

- [ ] **Step 1: `nom-et-https.md`** : schéma, adresses servies, limites et pourquoi, pare-feu, surveillance du nom et du certificat, partage de connexion (mesures de la tâche 1), go2rtc et `172.16.0.0/12`, réglages, pannes et où lire le journal, limites connues.
- [ ] **Step 2: Le runbook** : premier certificat, `just prepare-pi`, `just deploy`, lancement du web (`uv run uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3`), chaque point de la tâche 11 avec sa commande et son résultat attendu, retour en arrière (`.bak`, `sudo nft delete table inet marmotte`).
- [ ] **Step 3: Les autres fichiers.** `CLAUDE.md` : commandes, réglages (`MARMOTTE_DNS_ZONE`, `MARMOTTE_DNS_CREDENTIALS`, sans `MARMOTTE_FRONTEND_DIR`), module `naming`, retrait de `webapp`, pièges (adresses `172.16/12` et go2rtc ; go2rtc n'écoute que les adresses de son démarrage ; `add_header` dans une `location` ; tests de nginx sautés sur Mac).
- [ ] **Step 4: Vérifier** — Run: `grep -rn "8443" docs/features docs/runbooks CLAUDE.md backend frontend/README.md` ; Expected: seulement des mentions datées. `just lint` ; recherche des mentions interdites du skill `commit` ; Expected: rien.
- [ ] **Step 5: Commit** (accord de l'auteur) — `docs: document the name, HTTPS and their test on the Pi`

---

### Task 11: Livrable sur le Pi (avec l'auteur)

- [ ] **Step 1: Préparer** : `just prepare-pi`, `just deploy`, web, détection et notifications lancés ; app réinstallée sur l'iPhone ; anciens appareils retirés des destinataires dans « Téléphones ».
- [ ] **Step 2: Parcours** (runbook ; l'auteur coche) :
  1. box : l'app s'ouvre sans port ; une alerte et le live passent ;
  2. partage de connexion : l'app et le live s'ouvrent depuis le téléphone qui partage et depuis un invité ; délais notés ;
  3. adresse changée en pleine Sieste, live ouvert : délai de retour de l'état, puis de l'image, **sans geste** ; noter si l'alarme sonne et si la caméra passe par « en panne » pendant la relance de go2rtc ;
  4. Ethernet et Wi-Fi ensemble, puis câble retiré : le nom suit ;
  5. `certbot renew --dry-run`, puis un renouvellement forcé, live ouvert : nginx sert le nouveau certificat (`openssl s_client`), le live continue ;
  6. `timedatectl` : « synchronized: yes » après un démarrage, sur la box et sur le partage ;
  7. jeton faux, adresse changée : la notification du nom arrive après 5 minutes ; jeton remis : le nom est corrigé en une minute au plus ;
  8. rafale depuis le PC pendant une Sieste, live ouvert sur l'iPhone : des 429 sur le PC, live et alerte intacts ; pendant ce temps, un **nouvel appareil** installe l'app du premier coup ;
  9. par adresse IP : rien ; en IPv6 depuis la 4G, vers l'adresse publique du Pi : rien ; ports ouverts relevés ;
  10. mémoire et processeur de nginx, live ouvert sur deux appareils.
- [ ] **Step 3: Noter** dans `docs/plans/resultats-tests-prealables.md` (« Lot 7 ») ; ajuster les valeurs si besoin (commit à part) ; reporter au backlog ce qui sort du lot.
- [ ] **Step 4: Relire le backlog** (entrées 13, 22, 27), puis skills `pre-push` et `pr-create` (`Closes #9`).

### Task 12: Les PR de Dependabot en échec

*Ajoutée le 2026-12-20, à la demande de l'auteur.* À faire en fin de lot, après la fusion de la PR du lot 7 : les PR de Dependabot se vérifient contre `main`, qui change avec ce lot. Le 2026-12-20, trois PR sont ouvertes : #44 (dépendances du back, groupe « minor-patch » : jobs `backend` en échec), #43 (dépendances de développement du front, groupe « minor-patch » : job `frontend` en échec) et #26 (TypeScript 6 vers 7 : job `frontend` en échec).

- [ ] **Step 1: Rebaser** chaque PR sur `main` (commentaire `@dependabot rebase`, avec l'accord de l'auteur), puis relire la CI : une PR qui passe d'elle-même n'a plus rien à corriger.
- [ ] **Step 2: Comprendre** chaque échec qui reste (journal de la CI, notes de version de la dépendance) ; une mise à jour qui demande un vrai chantier (TypeScript 7, par exemple) se dit à l'auteur avant d'y toucher, et peut aller au backlog.
- [ ] **Step 3: Corriger** sur une branche par PR (`chore/<slug>`), à partir de la branche de Dependabot ; `just lint` et `just test` ; si `openapi.json` ou le client généré changent, `just api`.
- [ ] **Step 4: Commit, push et fusion** (accord de l'auteur pour chacun), PR par PR ; une PR remplacée par une autre est fermée avec un commentaire qui le dit.
