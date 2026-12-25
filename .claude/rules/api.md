---
paths:
  - "backend/marmotte/**/views/**"
  - "backend/marmotte/**/schemas/**"
  - "backend/marmotte/**/api_urls.py"
  - "backend/marmotte/api.py"
  - "backend/marmotte/urls.py"
---

# API (django-ninja)

- Un module expose son API ainsi : `schemas/<objet>.py` (classes `ninja.Schema`, suffixe `In` pour une entrée, `Out` pour une sortie), `views/<objet>.py` (un `Router` par fichier et ses routes), `api_urls.py` (un `router` qui assemble ceux de `views/` par `add_router`). `marmotte/api.py` monte le `router` de chaque module ; `marmotte/urls.py` sert le tout sous `/api/`. Modèle : `backend/marmotte/base/`.
- Chaque route déclare son schéma de réponse (`response=HealthOut`, ou un dictionnaire `{200: …, 404: …}` quand plusieurs codes sont possibles) et des paramètres et un retour typés : le schéma OpenAPI généré sert au client typé du front (P57).
- Les `tags` du `Router` regroupent les routes dans `/api/docs` : le nom du module.
- Erreurs attendues : renvoyer le bon code avec un schéma d'erreur déclaré, ou lever `ninja.errors.HttpError(<code>, "<message>")` ; une exception non gérée donne une 500, jamais un comportement voulu.
- Accès : l'API est **fermée par défaut** (`DeviceKeyAuth` sur `MarmotteApi`, lot 8) : clé d'appareil en cookie, et `Sec-Fetch-Site: same-origin` pour les écritures. Une route publique est une exception : `auth=None` en lecture, `auth=PublicSameOrigin()` en écriture, et dans `PUBLIC_ROUTES` de `marmotte/nest/tests/test_auth.py`. Aucune clé ni aucun code dans un journal ; dans une réponse, seulement le code d'invitation, à qui le demande.
- Temps réel : SSE pour pousser l'état vers l'app (P36, lot 4), pas de WebSocket.
- Les réponses sont en anglais pour les identifiants et clés JSON ; les textes montrés aux parents viennent de l'app (en français). Exception : les textes des notifications Web Push sont écrits par le Pi (`backend/marmotte/notifications/utils/texts.py`), puisque l'iPhone affiche le message déclaratif sans exécuter le code de l'app (D98).
