# Marmotte : spécifications fonctionnelles

> **Statut** : version 1.1 du 2026-11-19, avec les réponses de l'auteur (F-43 et F-53 confirmées, textes des notifications à définir plus tard, Android 13).
> **Rôle** : décrire ce que fait Marmotte **du point de vue des parents**, exigence par exigence, avec pour chacune un critère vérifiable. Le « comment » est dans les specs techniques : `docs/technique/choix-techniques-et-architecture.md`.
> **Traçabilité** : les identifiants **Dxx** (décisions) et **Pxx** (propositions validées) renvoient au journal des décisions du projet (non publié).
> **Conventions** : **F-xx** = exigence fonctionnelle ; **NF-xx** = exigence non fonctionnelle ; « Critère » = ce qu'on vérifie pour la déclarer remplie.

---

## 1. Objet et périmètre

Marmotte est un babyphone vidéo et son, fait maison, pour **surveiller le bébé pendant ses siestes**, à la maison comme en déplacement (amis, famille, salle des fêtes, lieux publics). Il prévient les parents **quand le bébé pleure ou fait du bruit**, et leur permet de **regarder le live** à tout moment depuis leur téléphone.

**Dans la V1** : live image et son, détection des pleurs et notifications, mise en place guidée, modes Sieste et Surveillance silencieuse, température et humidité, configuration du Wi-Fi sans écran, appairage des deux téléphones, mises à jour avec retour arrière, boîtier imprimé.

**Hors V1** : voir § 14.

---

## 2. Utilisateurs et vocabulaire

**Utilisateurs** : les **deux parents** (D33), chacun avec son téléphone : un iPhone et un Android (D3, D84). Pas d'accès invité.

*Amendé le 2026-12-08 (conception du lot 6, D114)* : l'app s'adapte aussi à une **tablette** (iPad Pro) et à un **PC**, en plus des deux téléphones : l'état et le live s'y tiennent côte à côte et peuvent rester affichés longtemps, écran allumé. Ces appareils s'appairent comme un téléphone (lot 8) ; en attendant, ils s'enregistrent par leurs notifications. Sur tablette ou PC, on peut passer l'activation des notifications et l'activer plus tard (F-07). *Amendé le 2026-12-24 (lot 8)* : l'appairage est fait.

| Terme | Sens |
|---|---|
| **Babyphone** | Le boîtier Marmotte, posé dans la chambre |
| **App** | L'app Marmotte installée sur l'écran d'accueil du téléphone |
| **Téléphone appairé** | Un téléphone autorisé à utiliser le babyphone |
| **Destinataire** | Un téléphone appairé qui reçoit les alertes et les notifications d'information |
| **Alerte** | Notification envoyée quand le bébé pleure, gémit, babille, rit ou crie |
| **Notification d'information** | Changement de mode, panne, mise à jour, changement de destinataires |
| **Mode Sieste** | Image, son, écoute par l'IA et alertes actives |
| **Mode Surveillance silencieuse** | Image et son, sans alerte (ex. moment de jeu) |
| **Mode Maintenance** | Pendant une mise à jour |
| **Mise en place** | Les étapes guidées de l'app avant la Sieste : cadrage, test du micro, choix du mode |
| **En service** | Le babyphone dont la Sieste ou la Surveillance silencieuse est lancée, jusqu'à « Terminer la sieste » ou « Terminer la surveillance » |
| **Réseau de configuration** | Le Wi-Fi que diffuse le babyphone quand il ne trouve aucun réseau connu |
| **Étiquette** | L'étiquette collée sous le boîtier (QR code, mot de passe, adresse, code d'appairage) |

---

## 3. Installation et appairage

**F-01 Préparation du boîtier** (D71, P47, § 6.5 des specs techniques)
Avant la première utilisation, un outil sur le PC prépare la carte SD (image Marmotte, secrets propres au boîtier, nom du babyphone dans le domaine de son propriétaire) et produit l'**étiquette à imprimer** : QR code du réseau de configuration, son mot de passe, adresse de la page de configuration, code d'appairage initial.
*Critère* : la carte préparée démarre ; l'étiquette imprimée permet de rejoindre le réseau de configuration et d'appairer le premier téléphone.

**F-02 Connexion au réseau sans intervention** (P3, D13)
Au démarrage, le babyphone essaie l'**Ethernet**, puis les **Wi-Fi déjà connus**. Il retient chaque réseau utilisé.
*Critère* : dans un lieu déjà visité, le babyphone se connecte seul, sans aucune manipulation.

*Amendé le 2026-12-26 (lot 9, construit et essayé en simulation ; jamais essayé sur le Pi)* : le câble passe d'abord ; quand il a internet depuis 1 minute, le Wi-Fi du Pi s'éteint. *Amendé le 2026-12-27* : vu sur le Pi. Détail : `docs/features/reseau.md`.

**F-03 Réseau de configuration** (D14, P4, P48, P49)
Si ni l'Ethernet ni aucun réseau connu ne répond **au démarrage**, au bout d'environ **45 secondes**, le babyphone diffuse son propre Wi-Fi, protégé par le **mot de passe de l'étiquette**. En s'y connectant (ou en scannant le QR code de l'étiquette), **la page de configuration s'ouvre toute seule** ; sinon, l'adresse de l'étiquette permet de l'ouvrir. La page liste les Wi-Fi visibles, permet de choisir le réseau du lieu et d'en saisir le mot de passe, puis explique au parent de remettre son téléphone sur ce même réseau.
*Critère* : sur iPhone et sur Android, la page s'ouvre seule ou par l'adresse de l'étiquette ; après saisie, le babyphone rejoint le réseau choisi et le retient.

*Amendé le 2026-12-26 (lot 9)* : le Wi-Fi de configuration se referme 60 s toutes les 5 minutes sans téléphone pour chercher les réseaux connus ; en service, aussi après 10 minutes sans toucher l'écran. *Amendé le 2026-12-27* : ces 10 minutes valent aussi hors service quand un réseau enregistré est vu (pas encore essayé sur le Pi). *Amendé le 2026-12-27* : il cherche aussi toutes les 60 s sans se fermer, et ne se ferme pas tant que ces recherches ne voient aucun réseau enregistré (la conception validée le 2026-12-26 le prévoyait si l'essai montrait qu'une recherche ne coupe pas les téléphones ; il l'a montré). Il rouvre après un réseau choisi qui échoue, et quand le câble perd internet sans que rien le remplace. *Amendé le 2026-12-27* : sur le Pi, la réouverture après un réseau qui échoue est vue ; celle après la perte d'internet par le câble ne l'est pas, ni la fermeture pour chercher.

**F-04 Installation de l'app** (D7, D84)
L'app s'installe sur l'écran d'accueil depuis le navigateur : **Safari sur iPhone** (même si Brave est le navigateur par défaut : Brave ne sait pas installer une app web sous iOS), **Chrome sur Android**. Une fois installée, elle s'ouvre comme une app, sans navigateur. Sur iPhone, l'installation est **obligatoire** pour recevoir les notifications.
*Critère* : l'app s'installe et s'ouvre en plein écran sur les deux téléphones ; le guide d'installation décrit le passage par Safari.

**F-05 Appairage du premier téléphone** (P40)
Dans l'app installée, on saisit le **code d'appairage initial** de l'étiquette. Ce code ne fonctionne **que si aucun téléphone n'est appairé**.
*Critère* : avec le code, le premier téléphone est appairé ; dès qu'un téléphone est appairé, le code initial est refusé.

*Amendé le 2026-12-24 (lot 8)* : le « téléphone » est un **appareil** (téléphone, tablette ou PC). Le premier crée le **nid** (nom, code de sécurité choisi, prénom) avec le code de l'étiquette, et sa personne devient super admin. Exception : le super admin qui n'a plus d'appareil revient avec ce code **et** le code de sécurité, nid intact. Sur téléphone et tablette, créer ou revenir demande l'app installée. Détail : `docs/features/appairage.md`.

**F-06 Ajout d'un téléphone** (P41)
Depuis un téléphone appairé, « **Ajouter un téléphone** » affiche un **QR code** (il ouvre l'adresse de l'app sur le nouveau téléphone, pour l'installer) et un **code à 6 caractères, valable 5 minutes, à usage unique**, à saisir **dans l'app installée** du nouveau téléphone. Le premier téléphone est prévenu quand l'appairage réussit.
*Critère* : le nouveau téléphone est appairé avec le code ; un code expiré ou déjà utilisé est refusé.

*Amendé le 2026-12-24 (lot 8)* : l'écran est « Appareils » et le bouton « Ajouter un appareil ». On rejoint avec le **nom du nid**, le **code de sécurité** et le code d'invitation ; l'appareil est rangé sous une personne (nouvelle ou existante) et peut en remplacer un. **6 appareils au plus.** Un membre invite pour lui-même ou pour d'autres ; seul le super admin invite à son nom. Le lien et le QR code se partagent, jamais le code. Rejoindre marche aussi dans un onglet du navigateur. Sont prévenus : l'appareil qui invite et ceux du super admin ; l'appareil remplacé reçoit seulement « Cet appareil a été retiré du nid ». Au retour du super admin, tous les appareils, le remplacé compris, qui reçoit aussi ce message de retrait.

**F-07 Autorisation des notifications** (§ 6.3 des notes)
Après l'appairage, l'app explique à quoi servent les notifications puis demande l'autorisation, **à la suite d'un geste du parent** (exigence de l'iPhone). Elle conseille d'ajouter l'app aux exceptions des modes « Ne pas déranger » et « Concentration » du téléphone.
*Amendé le 2026-12-08 (conception du lot 6, D117)* : au **premier lancement**, l'app guide l'installation (sur iPhone et iPad, dans Safari : le guide du passage par « Sur l'écran d'accueil » ; ailleurs, un bouton « Installer » quand le navigateur le propose), demande le nom de l'appareil, explique les notifications, puis demande l'autorisation sur « Activer », un geste du parent. Elle conseille les exceptions « Ne pas déranger » et « Concentration » et propose « Envoyer un test ». **« Plus tard »** est permis sur tout appareil : un rappel discret reste alors sur les écrans (un lien vers les réglages, pas une fenêtre) tant que les notifications ne sont pas actives. À chaque ouverture, l'app renvoie son abonnement au babyphone, sans rien dire. Avant le lot 8, il n'y a pas d'appairage : l'abonnement est enregistré tel quel.
*Amendé le 2026-12-10 (construction du lot 6)* : sur iPhone et iPad non installés dans Safari, l'app dit que les notifications ne marcheront pas et que le live marchera. La clé du babyphone est chargée avant le toucher d'« Activer », pour que l'autorisation et l'abonnement restent dans le même geste (exigence de l'iPhone).
*Critère* : sur les deux téléphones, l'autorisation est demandée et une notification de test arrive.

**F-08 Retrait d'un téléphone** (P42, P26, P27)
Depuis n'importe quel téléphone appairé, la liste des téléphones permet d'en **retirer** un. Le **dernier destinataire des alertes ne peut pas être retiré en mode Sieste** (bouton grisé, avec l'explication). Le téléphone retiré reçoit une dernière notification.
*Amendé le 2026-11-30 (conception du lot 4, D107)* : le dernier destinataire ne peut pas être retiré tant que le babyphone est **en service** (Sieste, compte à rebours ou Surveillance silencieuse), voir F-32.
*Critère* : un téléphone retiré n'accède plus à rien et affiche « Ce téléphone n'est plus appairé » (F-47).

*Amendé le 2026-12-24 (lot 8)* : chacun retire ses propres appareils ; retirer celui d'un autre demande le code de sécurité, sauf au super admin. Le dernier appareil du super admin ne se retire pas. Le message est « Cet appareil n'est plus appairé ». En service, c'est le **dernier destinataire joignable** (abonnement valide) qui ne se retire pas : un appareil injoignable ne compte pas et se retire toujours.

**F-09 Réinitialisation** (P43)
Un **bouton caché** dans le boîtier, maintenu une dizaine de secondes, **efface tous les appairages** et réactive le code initial de l'étiquette.
*Critère* : après réinitialisation, aucun téléphone n'a accès, et le code initial permet d'appairer un nouveau premier téléphone.

*Amendé le 2026-12-24 (lot 8)* : le bouton (GPIO 27) efface aussi le nid et les personnes, met fin au service en cours en prévenant tout le monde, et garde les réglages et le code de l'étiquette.

*Amendé le 2026-12-26 (lot 9)* : il efface aussi les Wi-Fi enregistrés, sauf le Wi-Fi de configuration, avec ou sans nid. *Amendé le 2026-12-27* : essayé sur le Pi avec un nid, pas sans nid.

**F-10 Protection des codes** (P44)
Après quelques essais de code erronés, le babyphone impose une attente avant d'accepter de nouveaux essais.
*Critère* : une série d'essais au hasard est ralentie puis bloquée temporairement.

*Amendé le 2026-12-24 (lot 8)* : 5 erreurs puis 5 minutes d'attente, par adresse (IPv4 ou réseau `/64`) pour l'appairage et par appareil pour le code de sécurité, jamais un compte commun.

---

## 4. Modes de surveillance

**F-11 Démarrage et compte à rebours** (D28, P20)
Quand le babyphone est **prêt** (caméra, micro et réseau opérationnels), un **compte à rebours de 30 secondes** démarre, affiché dans l'app (« Mode sieste dans 25 s »). Le **live est disponible pendant le compte à rebours**, pour orienter la caméra. À la fin, le babyphone passe en **mode Sieste**.
*Amendé le 2026-11-30 (conception du lot 4, D100, D101)* : le babyphone ne passe plus seul en Sieste. Au démarrage, il attend que le réseau, la caméra et le micro soient prêts, **au plus 2 minutes environ** ; au-delà, il continue avec ce qui marche et l'app affiche ce qui manque. Un parent fait ensuite la **mise en place** (F-56), ou la passe, et lance la Sieste : le **compte à rebours** (30 s par défaut, réglable) démarre alors, affiché dans l'app (« Mode sieste dans 25 s »), live disponible. Exception : après un redémarrage d'un babyphone en service, il reprend seul son mode (F-12).
*Critère* : de la mise sous tension à la Sieste, l'app affiche « démarrage », puis la mise en place, puis le compte à rebours lancé par le parent, puis « Sieste » ; caméra débranchée, la mise en place s'affiche au bout de 2 minutes environ, avec l'avertissement de F-60 ; le live fonctionne pendant le compte à rebours.

**F-12 Retour en Sieste après un redémarrage** (P21)
Après **tout redémarrage** (plantage, coupure brève), le babyphone repasse en Sieste après le compte à rebours.
*Amendé le 2026-11-30 (conception du lot 4, D105, D106)* : le babyphone remet le **mode en service** avant l'arrêt (§ 2), sans mise en place. En **Sieste**, il la reprend après le test automatique du micro (F-58) et le compte à rebours, et envoie « Babyphone redémarré, sieste reprise ». En **Surveillance silencieuse**, il la reprend tout de suite et envoie « Babyphone démarré en Surveillance ». S'il n'était pas en service (première mise en route, bouton « Terminer » de F-57), il attend la mise en place. Il ne distingue pas une coupure d'un débranchement volontaire : débranché sans « Terminer », il reprend son mode au branchement suivant.
*Critère* : un redémarrage provoqué en Sieste ramène en Sieste, et un redémarrage en Surveillance silencieuse ramène en Surveillance, chacun avec sa notification ; après « Terminer », un redémarrage mène à la mise en place.

**F-13 Surveillance silencieuse** (D30, D32, P23)
Depuis l'app, on active la Surveillance silencieuse pour une **durée choisie** (ex. 30 min, 1 h). Image, son et mesures de température continuent ; **aucune alerte**, filet « hurlement » compris.
*Amendé le 2026-11-30 (conception du lot 4, D101, D106, D108)* : c'est un mode à part entière, **sans durée** : elle dure jusqu'à ce qu'un parent lance la Sieste ou la termine (F-57). Elle se lance tout de suite, **sans mise en place ni compte à rebours**. Une durée facultative avec retour en Sieste est une piste pour la V2.
*Critère* : pendant ce mode, des pleurs et des cris ne déclenchent aucune alerte.

**F-14 Retour automatique en Sieste** (D32)
À la fin de la durée, le babyphone repasse **seul** en Sieste et envoie « **Mode sieste réactivé** ». On peut **prolonger** avant la fin.
*Amendé le 2026-11-30 (conception du lot 4, D108)* : **retirée pour la V1**. La Surveillance silencieuse n'a plus de durée (F-13) : elle ne repasse plus seule en Sieste. Piste V2 : une durée facultative, si elle s'avère utile.
*Critère* : sans objet en V1.

**F-15 Mode visible et partagé** (P22, P28)
Le mode en cours est **affiché en grand** dans l'app. Un changement de mode fait par un parent est **notifié aux destinataires**.
*Critère* : un changement de mode sur un téléphone produit une notification sur l'autre (s'il est destinataire) et l'affichage se met à jour.

**F-16 Mode Maintenance** (D46)
Pendant une mise à jour, le babyphone est en **Maintenance**, affiché dans l'app et notifié.
*Critère* : voir F-53.

**F-56 Mise en place** (D101)
Avant la Sieste, l'app guide le parent en trois étapes : **cadrage** (le live s'affiche, on oriente la caméra), **test du micro** avec un bruit (F-58), puis **choix du mode** : **Sieste**, après un compte à rebours dont la durée se règle (30 s par défaut, modifiable aussi au lancement), ou **Surveillance silencieuse**, tout de suite. La mise en place **peut être passée** quand la pièce n'a pas changé depuis la dernière sieste. La Surveillance silencieuse n'en a pas besoin : les alertes y sont coupées.
*Critère* : après le démarrage, l'app propose la mise en place ; on peut la suivre jusqu'au bout ou la passer, puis lancer l'un ou l'autre mode.

**F-57 Terminer la sieste ou la surveillance** (D105, D106, P74)
Un bouton « **Terminer la sieste** » ou « **Terminer la surveillance** », selon le mode, met fin au service (compte à rebours, Sieste ou Surveillance silencieuse) : le babyphone revient à la mise en place, sans alerte, et prévient les destinataires. Sans ce bouton, un babyphone débranché reprend son mode au branchement suivant (F-12).
*Critère* : après le bouton, aucune alerte ne part, les destinataires sont prévenus, et un redémarrage mène à la mise en place.

**F-58 Test du micro** (D102)
Le micro est testé de deux façons :
- **automatiquement à chaque démarrage**, sans personne : le micro doit renvoyer un vrai signal (une pièce calme fait un léger souffle ; un micro débranché renvoie un silence parfait). Ce test décide seul si la Sieste est possible. Il ne repère pas un micro qui renvoie un bruit constant sans rien entendre : c'est le rôle du second test ;
- **avec un bruit du parent** (parler, taper dans les mains) pendant **5 secondes**, dans la mise en place et à tout moment depuis l'app, qui montre si le micro a entendu. Réussi, il ne bloque rien ; raté, le micro passe en panne (F-59), et le test peut être refait.

*Critère* : micro débranché, le test automatique échoue ; micro branché, un bruit pendant le test avec le parent est entendu, et ce même test sans bruit échoue.

**F-59 Micro en panne** (D103)
Si le micro ne marche pas (test raté, ou micro muet en cours de route), la **Sieste est impossible** : aucune alerte ne peut partir. L'app l'affiche, et une notification prévient les destinataires. On ne peut plus lancer la Sieste : seule la **Surveillance silencieuse** peut être activée (image seulement, ni son ni alerte). Quand le micro revient (par exemple après la relance de la détection), le babyphone le teste à nouveau : en **Sieste**, les alertes reprennent seules, avec une notification ; en **Surveillance silencieuse**, le babyphone y reste, et la notification propose de lancer la Sieste (P74).
*Critère* : micro débranché pendant une Sieste, la notification arrive et l'app ne propose plus que la Surveillance ; micro rebranché, les alertes reprennent et une notification le dit.

---

## 5. Détection et alertes

**F-17 Ce qui déclenche une alerte** (D19, P10, D29)
En **mode Sieste uniquement**, les **sons de voix d'un bébé** : pleurs, gémissements, babillages, rires.
*Critère* : sur le banc d'essai, ces sons déclenchent une alerte (cf. NF-04).

**F-18 Ce qui ne déclenche pas d'alerte** (D19, P10)
Le bruit ambiant, les conversations, la musique, la télévision, les bruits d'objets (coup contre le lit, jouet qui tombe).
*Amendé le 2026-11-26 (banc d'essai, lot 2)* : au plus deux fausses alertes par tranche de 2 heures, au lieu d'une. YAMNet alerte sur une porte qui grince (1,33 fausse alerte par 2 h au banc, sur 6 h de bruits de fond) ; l'auteur l'accepte : elle peut signaler que quelqu'un entre dans la pièce.
*Critère* : sur le banc d'essai, au plus deux fausses alertes par tranche de 2 heures de bruits de fond (NF-04).

**F-19 Délai d'alerte** (D24, P18)
Un pleur qui dure est notifié **au plus environ 8 secondes après son début**. Un pleur peut passer inaperçu environ 5 secondes s'il est capté dans les 3 secondes suivantes.
*Critère* : sur le banc d'essai, l'alerte de chaque pleur de plus de 8 secondes part dans ce délai.

**F-20 Hurlement** (D25, P16, P17)
Un **hurlement n'est jamais raté**, même au prix d'une fausse alerte : une alerte part si le son dépasse **nettement le bruit de fond** pendant environ une seconde, ou si l'IA reconnaît un cri. Il **passe outre la pause anti-rafale**. Le seuil est relatif au bruit de fond du lieu, pour ne pas sonner sans arrêt en salle des fêtes.
*Amendé le 2026-11-25 (banc d'essai, lot 2)* : l'alerte ne part plus que si l'IA reconnaît un cri. Sur le niveau seul, elle donnait des dizaines de fausses alertes par sieste (toux, casseroles, musique). Elle garde sa propre pause, pour ne pas sonner à chaque respiration d'un long cri.
*Critère* : un cri fort déclenche une alerte même pendant la pause anti-rafale.

**F-21 Pas de rafale** (P12)
Un pleur qui dure déclenche **une notification, puis une pause** (durée réglable) avant la suivante.
*Critère* : un pleur continu de 2 minutes produit une première alerte, puis une seule par pause.

**F-22 Texte de l'alerte** (P14)
Le texte dit **ce qui a été entendu** et **l'heure** (§ 15).
*Critère* : les textes du § 15 sont utilisés.

**F-23 Sensibilité réglable** (P13)
La sensibilité de la détection se règle dans l'app.
*Amendé le 2026-11-26 (banc d'essai, lot 2)* : la sensibilité ne monte jamais le seuil des pleurs. Faible et moyenne gardent celui réglé sur le banc d'essai ; seule forte le baisse, pour des pleurs plus faibles. Elle règle surtout les autres sons du bébé (gémissements, babillages, rires).
*Critère* : sur le banc d'essai, aucune sensibilité ne manque un pleur de plus de 8 secondes, et la forte déclenche sur des pleurs plus faibles.

**F-24 Priorité des alertes** (P19)
Les alertes sont envoyées avec la **priorité haute** des notifications web.
*Critère* : vérifiable dans les journaux d'envoi.

**F-25 Toucher l'alerte ouvre le live** (D5)
Toucher une alerte ouvre l'app **directement sur le live**.
*Amendé le 2026-12-08 (conception du lot 6, D115)* : le live démarre avec le son quand le navigateur l'accepte. Quand il le refuse (toujours sur iPhone et iPad, souvent sur PC), l'image démarre **muette** avec un grand « Toucher pour le son » : sur iPhone, **le son vient après un toucher**, un toucher de notification ne comptant sans doute pas comme un geste. **À confirmer sur l'iPhone** au livrable du lot 6 (`docs/runbooks/tester-l-app.md`, étape 4), puis à amender d'après l'essai. Un seul bouton à trois états règle le son : son, coupé pour ce live, coupé et gardé (le live suivant démarre muet).
*Amendé le 2026-12-12 (livrable du lot 6)* : confirmé sur l'iPhone (iOS 27, app installée) : l'alerte touchée ouvre le live avec l'image, et **le son vient après un toucher** sur « Toucher pour le son ». Décision de l'auteur : c'est accepté pour la V1. Le critère devient : une alerte touchée mène au live, l'image sans autre manipulation, le son après un toucher.
*Critère* : depuis l'écran verrouillé, une alerte touchée mène au live, image et son, sans autre manipulation (si le téléphone est sur le réseau du babyphone).

**F-26 Une alerte n'est jamais perdue** (P73)
Une alerte part même si un composant du babyphone (API, live, service de notifications) est en panne à ce moment-là.
*Amendé le 2026-11-26 (lot 3)* : l'alerte est écrite en base avant tout envoi. Si le service de notifications ne l'a pas envoyée au bout d'environ **2 secondes** (arrêté, ou figé avant de la prendre), la détection l'envoie elle-même ; si le service s'est figé **en plein envoi**, elle la reprend au bout d'environ **10 secondes**. Si la base refuse même l'écriture (carte SD en lecture seule, disque plein), la détection envoie l'alerte depuis une copie en mémoire des abonnements.
*Critère* : service de notifications arrêté exprès, un pleur du banc d'essai produit quand même une alerte ; il en va de même avec le service de notifications figé, l'alerte arrivant environ 2 secondes après la décision.

---

## 6. Live

**F-27 Accès au live** (D10, P6)
Seuls les **téléphones appairés** voient le live, et seulement depuis **le même réseau** que le babyphone (V1). Une autre personne sur le même Wi-Fi n'y a pas accès.
*Critère* : un téléphone non appairé sur le même Wi-Fi n'obtient ni l'image ni le son.

**F-28 Qualité du live** (D45)
Délai **inférieur à 1 seconde** ; **1080p à 25-30 images/s** si le Pi et le Wi-Fi suivent, sinon **720p** ; **noir et blanc la nuit** (infrarouge) ; **son mono** en qualité voix.
*Amendé le 2026-12-04 (conception du lot 5, D109, D110)* : le jour et la nuit se choisissent **à la main** dans l'app, avec **un seul interrupteur Jour / Nuit** : la nuit, le filtre infrarouge est retiré et c'est l'**app** qui affiche l'image en noir et blanc (le flux reste en couleur) ; le choix est gardé après un redémarrage, et passer de l'un à l'autre ne coupe pas le live. La bascule automatique est reportée en **V2**.
*Critère* : délai mesuré (chronomètre filmé) sous 1 seconde ; image et son nets et synchronisés.

**F-29 Zoom au doigt** (D45)
On zoome sur l'image en écartant deux doigts.
*Critère* : le zoom fonctionne sur les deux téléphones.

**F-30 Hors du réseau du babyphone** (P5)
Si le téléphone n'est pas sur le même réseau, l'app l'affiche clairement (« Tu n'es pas sur le réseau du babyphone ») au lieu d'un écran noir. Les **notifications arrivent partout**, tant que le babyphone a internet.
*Amendé le 2026-12-08 (conception du lot 6, D116)* : l'app ne sait pas distinguer un appareil sur un autre réseau d'un babyphone éteint ; elle dit donc « Le babyphone ne répond pas. Es-tu sur le même Wi-Fi que lui ? Est-il branché ? ». Un appareil sans réseau (`navigator.onLine` faux) a son propre message : « Cet appareil n'a plus de réseau. Vérifie son Wi-Fi. ». L'app ouverte hors du réseau du babyphone reste sur l'état, avec ce message au bout de 8 s au plus, jamais sur un écran noir ; les textes sont provisoires (lot 12).
*Amendé le 2026-12-10 (construction du lot 6)* : sur iOS, `navigator.onLine` peut rester vrai sur un Wi-Fi sans issue ; l'app retombe alors sur « Le babyphone ne répond pas », qui reste juste. L'app s'ouvre sans réseau (service worker) et affiche son message ; une alerte arrive quand même (`docs/runbooks/tester-l-app.md`, étape 8).
*Critère* : téléphone en 4G, l'app affiche le message ; une alerte arrive quand même.

**F-31 Caméra permanente ou à la demande** (D61)
Par défaut, la caméra reste **allumée en permanence** (live instantané, caméra surveillée). Un réglage permet de passer en **caméra à la demande** (allumée seulement quand quelqu'un regarde), par exemple sur batterie. L'app affiche alors « caméra en veille » au lieu d'une alerte.
*Critère* : en mode « à la demande », le live s'ouvre en quelques secondes et l'état ne signale aucune panne.

---

## 7. Destinataires des notifications

**F-32 Choix des destinataires** (D34, D35, P26)
On choisit quels téléphones appairés reçoivent les alertes. En mode Sieste, **au moins un** téléphone doit les recevoir : couper le dernier est impossible (bouton grisé, avec l'explication).
*Amendé le 2026-11-30 (conception du lot 4, D107)* : au moins un destinataire **tant que le babyphone est en service** (compte à rebours, Sieste ou Surveillance silencieuse), pas seulement en Sieste. À la mise en place, on peut tout couper, mais **lancer un mode sans destinataire est refusé** : l'app demande d'en choisir un.
*Amendé le 2026-12-24 (lot 8)* : en service, au moins un destinataire **joignable** (abonnement valide). Un destinataire à l'abonnement mort ne compte pas, et se coupe toujours.
*Critère* : impossible de laisser zéro destinataire quand le babyphone est en service, ou de lancer un mode sans destinataire.

**F-33 « Je prends les alertes »** (D36, P25)
Un bouton, en un geste, fait de ce téléphone **le seul destinataire**. Un réglage à côté permet « les deux ».
*Amendé le 2026-12-08 (conception du lot 6, D118)* : le réglage « les deux » devient **« Tous les appareils »**, puisque l'app peut compter des tablettes et des PC : il met à vrai chaque appareil dont l'abonnement est valide, sans nouvelle route (un `PATCH` par appareil). Un appareil sans notifications ne peut pas prendre les alertes : le bouton est grisé et l'app explique pourquoi.
*Amendé le 2026-12-10 (construction du lot 6)* : « Tous les appareils » dit un échec partiel (« N appareils sur M ont été changés. Les autres n'ont pas pu l'être. »). « Je prends les alertes » est aussi grisé, avec sa raison, quand l'identifiant de l'appareil n'est plus connu du babyphone ou que son propre abonnement est invalide.
*Amendé le 2026-12-24 (lot 8)* : en service, le babyphone le refuse aussi (`last_recipient`) à un appareil sans abonnement valide tant qu'un destinataire est joignable.
*Critère* : après le geste, seul ce téléphone reçoit les alertes.

**F-34 Gestion croisée** (P24)
Depuis n'importe quel téléphone appairé, on active ou coupe les notifications **des deux** téléphones (en V1, un téléphone hors du réseau ne peut pas joindre le babyphone : l'autre parent le fait pour lui).
*Critère* : le téléphone A retire le téléphone B des destinataires.

**F-35 Prévenir le téléphone retiré** (P27)
Un téléphone retiré des destinataires par l'autre reçoit une **dernière notification** : « Tu ne reçois plus les alertes du babyphone ».
*Critère* : la notification arrive sur le téléphone retiré.

**F-36 Notifications d'information** (P28)
Elles suivent **les mêmes destinataires** que les alertes.
*Critère* : un téléphone non destinataire ne reçoit pas les notifications d'information.

**F-37 Abonnement invalide** (P29)
Si un téléphone ne peut plus recevoir de notifications (app désinstallée, autorisation retirée), le babyphone le détecte, **prévient l'autre téléphone**, et l'app l'affiche. S'il ne reste **aucun destinataire valide**, l'app affiche une **grosse alerte** à l'ouverture.
*Critère* : autorisation retirée sur un téléphone, l'autre est prévenu au prochain envoi.

*Amendé le 2026-12-24 (lot 8)* : au lancement d'une Sieste, un destinataire resté plus de 7 jours sans ouvrir l'app est aussi signalé, une fois (Apple ne signale pas toujours le retrait).

---

## 8. Température et humidité

**F-38 Mesures** (D17, D41, D43, P30)
Une mesure **au démarrage du mode Sieste**, puis **une par minute**, en Sieste comme en Surveillance silencieuse.
*Critère* : la valeur affichée se met à jour chaque minute.
*Amendé le 2026-12-29 (lot 10)* : la mesure est **permanente**, dès le démarrage du web et hors service aussi, toutes les **55 s** ; rien n'est gardé. La température de la puce du Pi est mesurée au même rythme, et un avertissement s'affiche à partir de 80 °C. Construit et essayé en partie sur le Pi le 2026-12-29 (`docs/features/temperature.md`).

**F-39 Affichage en couleurs** (D43, P31)
Température et humidité sont **seulement affichées** (pas d'alerte ni de courbe en V1), avec un code **vert / jaune / orange** à seuils fixes (**à sourcer**) :

| | Vert | Jaune | Orange |
|---|---|---|---|
| Température | 18 à 20 °C | 16 à 18 °C ou 20 à 22 °C | sous 16 °C ou au-dessus de 22 °C |
| Humidité | 40 à 60 % | 30 à 40 % ou 60 à 70 % | sous 30 % ou au-dessus de 70 % |

*Critère* : les couleurs correspondent aux seuils.
*Amendé le 2026-12-29 (lot 10)* : sources des seuils verts : [sante.fr (mpedia)](https://www.sante.fr/comment-coucher-votre-bebe-pour-lui-assurer-confort-et-securite) pour la température, [sante.fr (RecoSanté)](https://sante.fr/comment-limiter-lhumidite-dans-son-logement) pour l'humidité ; les bornes jaunes et orange sont un choix du projet. Chaque couleur est doublée d'une marque (● ▲ ⚠) et d'un mot lu (NF-09).

**F-40 Dernière mesure et capteur indisponible** (P32)
L'app affiche **l'heure de la dernière mesure**. Si le capteur ne répond plus, la valeur passe en **gris « capteur indisponible »**, sans notification.
*Critère* : capteur débranché, l'affichage passe en gris dans les deux minutes.
*Amendé le 2026-12-29 (lot 10)* : « Capteur indisponible » quand la dernière bonne mesure a 120 s, ou sans aucune mesure.

**F-41 Correction réglable** (P62)
Un **décalage de correction** (ex. −0,5 °C) se règle dans l'app, après comparaison avec un thermomètre de référence.
*Critère* : la valeur affichée tient compte du décalage.
*Amendé le 2026-12-29 (lot 10)* : de −5 à +5 °C, par dixième.

---

## 9. État du babyphone et pannes

**F-42 État visible** (D26)
L'app affiche en permanence : **en ligne**, **âge de la dernière image**, **micro actif**, **IA active**, **mode**, et l'état des destinataires.
*Critère* : chaque indicateur change d'état quand on débranche ou arrête le composant correspondant.
*Amendé le 2026-12-29 (lot 10)* : « en ligne » se lit au message de coupure (F-43) ; l'âge de la dernière image ne s'affiche que quand l'image n'arrive plus. S'ajoutent le réseau (« sans internet » compris), les avertissements de panne, la température et l'heure pas encore réglée.

**F-43 Babyphone injoignable** (D26)
Si le babyphone ne répond plus alors que l'app est ouverte, l'app affiche une **grosse alerte**.
*Amendé le 2026-12-08 (conception du lot 6, D116)* : F-43 est **avancée au lot 6** (F-44, la notification envoyée par le babyphone, reste au lot 10 ; F-45, le veilleur, à la V2). L'app distingue trois causes, la plus forte d'abord : l'appareil n'a plus de réseau, le babyphone ne répond pas alors que l'appareil a du réseau, le live est en panne alors que le babyphone répond. Le message arrive en moins de 30 s (20 s de silence du flux d'état, que le babyphone alimente au moins toutes les 15 s). **Sans nouvelles du babyphone pendant 2 minutes, alors qu'il était en service** (Surveillance comprise, Maintenance exclue) et que l'app est visible, **l'appareil qui regarde sonne lui-même** : bips, vibration et grand message, même son coupé et gardé, jusqu'à « Arrêter l'alarme » ou au retour du babyphone. Sur iPhone, il faut un toucher préalable dans l'app pour que le son soit permis, sinon l'alarme est visuelle. App en arrière-plan ou écran verrouillé, rien ne tourne (F-45).
*Amendé le 2026-12-10 (construction du lot 6)* : le temps passé en arrière-plan ne compte jamais : au retour au premier plan, l'app relance le flux et recompte à partir de ce retour (message au plus 20 s plus tard, alarme 2 minutes plus tard). La valeur de 30 secondes reste « à confirmer en recette » (`docs/runbooks/tester-l-app.md`, étape 7). Détail : `docs/features/app.md`.
*Amendé le 2026-12-20 (construction du lot 7)* : nginx est devant le web. Un web arrêté ne refuse plus la connexion : nginx répond 502 ou 504, et l'app les lit comme « Le babyphone ne répond pas » ; un flux d'état que le serveur a fermé est rouvert au bout de 3 s, sans attendre les 20 s de silence. Un appareil qui envoie trop de requêtes reçoit « Trop de demandes, réessaie dans quelques secondes » (limites par adresse, `docs/features/nom-et-https.md`).
*Critère* : babyphone débranché, l'alerte s'affiche dans l'app ouverte en moins de 30 secondes (valeur à confirmer en recette).

**F-44 Auto-surveillance** (D26)
Si la caméra, le micro, l'IA ou l'envoi des notifications plante, le babyphone **relance le composant** et **envoie une notification d'information**.
*Amendé le 2026-12-20 (construction du lot 7, D123)* : deux pannes qui ne se voient pas viennent s'ajouter, dites par le web sans relancer de composant. Un **certificat dont le renouvellement est en retard** (il reste moins d'un cinquième de sa durée : 13 jours sur 64) : un avertissement sur l'écran d'état de l'app (« Le certificat du babyphone expire dans N jours. Laisse-le branché sur un réseau qui a internet. ») et une notification, au plus une par semaine ; rien n'est dit pendant les 15 premières minutes après le démarrage, et un Pi à l'heure fausse ne dit rien. Un certificat **expiré** a la notification, et le même avertissement dans l'app (« expire aujourd'hui »), mais l'app ne l'affiche normalement pas : le navigateur refuse un certificat expiré, l'app ne peut plus joindre le babyphone (seule une page déjà ouverte, ou un avertissement du navigateur passé outre, le montre). Un **nom qui reste faux** 5 minutes (l'adresse du babyphone a changé et n'a pas pu être mise à jour) : une notification, une seule par incident. Textes dans le tableau du § 15.
*Amendé le 2026-12-22 (relecture finale)* : le seuil est un cinquième exact, soit 12,8 jours sur 64 (et non 13).
*Amendé le 2026-12-29 (lot 10)* : le babyphone relance ce qui s'arrête ou se bloque et la caméra figée regardée, mais ne notifie que si la panne dure **40 s** ou se produit **3 fois en 10 minutes**, et seulement en service (le retour, lui, est dit même hors service) ; « Micro en panne » garde ses règles. Quand la relance ne suffit pas, l'app propose de redémarrer le babyphone. Détail et limites : `docs/features/surveillance.md`.
*Critère* : composant arrêté exprès, il redémarre et la notification arrive.

**F-45 Trou accepté en V1** (D26)
Une **coupure de courant** ou une **perte de Wi-Fi** du babyphone ne se voit **qu'en ouvrant l'app** (le veilleur à la maison viendra en V2, D27).
*Critère* : documenté dans le guide d'utilisation.

**F-46 Coupure réseau pendant une sieste** (P48)
Une coupure en cours de route n'ouvre pas le réseau de configuration : le babyphone **retente ses réseaux connus**.
*Critère* : box redémarrée pendant une sieste, le babyphone se reconnecte seul.

*Amendé le 2026-12-26 (lot 9)* : le babyphone relance lui-même une recherche toutes les 2 minutes. Une exception ouvre le Wi-Fi de configuration : la perte d'internet par le câble, sans Wi-Fi pour le remplacer. Jamais essayé sur le Pi.

**F-47 Téléphone désappairé** (P45)
Si le babyphone ne reconnaît plus le téléphone, l'app affiche « **Ce téléphone n'est plus appairé** » et explique comment refaire l'appairage.
*Critère* : après un retrait (F-08), l'app affiche ce message.

*Amendé le 2026-12-24 (lot 8)* : le message est « Cet appareil n'est plus appairé ». Aucune alarme de coupure ne sonne alors.

**F-60 Caméra en panne** (D104)
Si la caméra ne répond pas, au démarrage ou en cours de route, l'app affiche un **avertissement**. La Sieste continue : les alertes ne dépendent pas de la caméra. Un parent peut **accepter la panne** : l'avertissement devient un petit indicateur jusqu'au retour de la caméra. Accepter n'est jamais nécessaire pour lancer ou garder la Sieste (après un redémarrage la nuit, personne ne serait là pour le faire). En caméra à la demande (F-31), une caméra en veille n'est pas une panne.
*Amendé le 2026-12-04 (conception du lot 5, D111)* : caméra en panne et micro qui marche, le live s'ouvre **avec le son seul**, et l'app affiche « Caméra indisponible, son seul ».
*Critère* : caméra débranchée, l'avertissement s'affiche et les alertes continuent ; accepté, il devient un indicateur ; caméra rebranchée, l'indicateur disparaît.

---

## 10. Réseaux Wi-Fi

**F-48 Ajout de réseaux à l'avance** (P46)
Depuis l'app, on enregistre à l'avance des Wi-Fi (grands-parents, amis) et le **partage de connexion de chaque téléphone**. Sur place, il suffit de brancher le babyphone.
*Critère* : un réseau ajouté depuis l'app est rejoint automatiquement sur place.

*Amendé le 2026-12-26 (lot 9)* : hors du Wi-Fi de configuration, l'app enregistre sans essayer : un mot de passe faux ne se voit que sur place. Tous les appareils du nid ajoutent et suppriment. *Amendé le 2026-12-27* : la suppression et un ajout hors du Wi-Fi de configuration sont essayés sur le Pi, pas un mot de passe faux enregistré ainsi.

**F-49 Liste des réseaux connus** (P46)
L'app liste les réseaux connus et permet d'en **supprimer**.
*Critère* : un réseau supprimé n'est plus rejoint.

*Amendé le 2026-12-26 (lot 9)* : le réseau utilisé ne se supprime pas. Jamais essayé sur le Pi.

**F-50 App utilisable sur le réseau de configuration** (P50)
Un téléphone déjà appairé, connecté au réseau de configuration, peut choisir le Wi-Fi **depuis l'app** (sans notifications, faute d'internet).
*Critère* : la configuration du Wi-Fi fonctionne depuis l'app sur le réseau de configuration.

*Amendé le 2026-12-26 (lot 9)* : sur ce réseau, la Sieste est refusée (aucune alerte ne partirait) ; un appareil non appairé est renvoyé vers la page de configuration. *Amendé le 2026-12-27* : le refus de la Sieste est vu sur le Pi, pas le renvoi.

**F-51 Lieux publics** (D13)
Dans un lieu public, le babyphone et l'autre téléphone se connectent au **partage de connexion d'un téléphone**.
*Amendé le 2026-12-20 (construction du lot 7, D125)* : le babyphone s'ouvre à `https://sentinelle.<domaine>.fr` sur le partage de connexion d'un téléphone comme sur la box, sans rien régler. Le nom suit l'adresse du babyphone, et, sur un réseau dont l'opérateur est en IPv6 seul (DNS64), le babyphone publie aussi son adresse IPv6, que le pare-feu réserve au même réseau. Le live repart seul après un changement d'adresse. *Mesuré le 2026-12-21/22 (lot 7, tâche 11)* : appareils et délais dans `docs/plans/resultats-tests-prealables.md`, « Lot 7 ». Détail : `docs/features/nom-et-https.md`.
*Critère* : sieste d'essai complète sur le partage de connexion de chaque téléphone.

*Amendé le 2026-12-26 (lot 9)* : deux profils par réseau (5 GHz préféré) et essais sans fin sont écrits dans la version `nmcli`, jamais essayée sur le Pi ; l'exigence n'est pas déclarée tenue avant l'essai sur le Pi. *Amendé le 2026-12-27* : sur le Pi, le départ sur le profil 5 GHz est vu, pas le relais ni les essais sans fin ; le partage de l'iPhone n'a pas été rejoint à l'essai, à refaire ; l'exigence n'est toujours pas déclarée tenue.

---

## 11. Mises à jour

**F-52 Mise à jour disponible** (D46)
L'app affiche « **Mise à jour disponible** ». Un **rappel discret** apparaît si elle attend depuis longtemps (environ 15 jours).
*Critère* : une nouvelle version publiée est signalée dans l'app.

**F-53 Lancement et déroulement** (D46, P53)
Un parent lance la mise à jour **en dehors du mode Sieste** (le bouton est indisponible en Sieste, avec l'explication). Le babyphone passe en **Maintenance**, se met à jour, redémarre et **vérifie que tout fonctionne** (live, son, IA, réseau). Le résultat est notifié : « Mise à jour réussie » ou « Mise à jour annulée ».
*Critère* : une mise à jour réussie aboutit à la nouvelle version et à la notification.

**F-54 Retour arrière automatique** (D46, D71)
En cas d'échec, le babyphone **revient tout seul à la version précédente**, réglages compris, et le notifie.
*Critère* : une mise à jour volontairement défectueuse est annulée et le babyphone fonctionne comme avant.

**F-55 Où mettre à jour**
L'app conseille de faire la mise à jour **à la maison** : elle télécharge plusieurs centaines de Mo, ce qui est déconseillé sur un partage de connexion.
*Critère* : le conseil apparaît avant le lancement.

---

## 12. Réglages

| Réglage | Valeur par défaut | Exigence |
|---|---|---|
| Sensibilité de la détection | Moyenne (réglée sur le banc d'essai) | F-23 |
| Pause anti-rafale | À régler sur le banc d'essai | F-21 |
| Caméra permanente ou à la demande | Permanente | F-31 |
| Correction de température | 0 °C | F-41 |
| Destinataires des alertes | Les téléphones appairés | F-32 à F-34 |
| Réseaux Wi-Fi connus | Ceux déjà utilisés | F-48, F-49 |
| Durée de Surveillance silencieuse | Aucune : jusqu'à un changement de mode (D108) | F-13 |
| Durée du compte à rebours avant la Sieste | 30 s (modifiable aussi au lancement) | F-11, F-56 |

---

## 13. Exigences non fonctionnelles

**NF-01 Confidentialité** (D9, D11, D66, D85, P1)
L'image et le son **ne sortent jamais du réseau local** et ne passent par **aucun tiers**. Aucun compte, aucun cloud. Internet sert uniquement aux notifications (texte seul, chiffré de bout en bout), aux mises à jour, à la mise à jour du nom, au certificat et à l'heure.
*Critère* : une capture du trafic sortant du babyphone ne montre que ces destinations.

**NF-02 Aucun enregistrement** (D6)
Aucune image ni aucun son n'est stocké, ni sur le babyphone ni ailleurs.
*Critère* : aucun fichier audio ou vidéo n'est écrit pendant une sieste.

**NF-03 Délais**
Live sous 1 seconde (F-28) ; alerte envoyée au plus ~8 secondes après le début d'un pleur qui dure (F-19). La **livraison** par Apple ou Google ajoute en général quelques secondes, **sans garantie** (§ 14).

**NF-04 Fiabilité de la détection** (D23, D81)
Sur le banc d'essai : **zéro pleur manqué** parmi ceux qui durent plus de 8 secondes ; **au plus une fausse alerte par sieste de 2 heures**.
*Amendé le 2026-11-26 (banc d'essai, lot 2)* : **au plus deux fausses alertes** par sieste de 2 heures. YAMNet alerte sur une porte qui grince (1,33 fausse alerte par 2 h au banc, sur 6 h de bruits de fond) ; l'auteur l'accepte : elle peut signaler que quelqu'un entre dans la pièce.
*Critère* : seuils vérifiés à chaque modification de la détection (intégration continue).

**NF-05 Endurance**
Le live tient **au moins une heure** sans coupure vers les deux téléphones ; la surveillance tient une sieste de **2 heures et plus**.
*Critère* : recette sur le vrai matériel avant chaque version.

**NF-06 Installation rapide sur place** (§ 1.1 des notes)
Dans un lieu connu, **brancher suffit**. Aucun écran, aucun clavier.

**NF-07 Compatibilité** (D84)
iPhone sous **iOS 27** (app installée depuis Safari ; iOS 16.4 au minimum pour les notifications) ; Android **13** avec **Chrome** (modèle à préciser).
*Amendé le 2026-12-08 (conception du lot 6, D114)* : l'app marche aussi sur **tablette** (iPad Pro, Safari) et sur **PC** (Chrome, Firefox, Safari ; Edge est refusé par le back, Brave demande un réglage pour le push). Sur un écran assez large et assez haut (900 x 600 px au moins), l'état et le live se tiennent côte à côte ; un téléphone en paysage montre le live seul, en plein écran.
*Amendé le 2026-12-10 (construction du lot 6)* : l'essai sur un vrai Android passe à la recette finale (lot 13), faute d'Android sous la main ; Chrome sur le PC tient lieu de chemin Google.

**NF-08 Langue** (D51)
Interface et documentation **en français**.

**NF-09 Sobriété et accessibilité** (P59)
La 3D se met en pause pendant le live ; l'app respecte le réglage « réduire les animations » du téléphone.

**NF-10 Autonomie sur batterie** (D38, § 6.9 des notes)
Sur la batterie UGREEN PB722, plusieurs siestes par charge (estimation : 8 à 15 heures, **à mesurer**). Le babyphone ne connaît pas le niveau de la batterie : le vérifier sur l'écran de la batterie avant la sieste.

**NF-11 Sécurité physique**
Le boîtier et ses câbles sont installés **à plus d'un mètre du lit** (recommandation à sourcer, § 6.11 des notes). Le guide d'utilisation le rappelle.

---

## 14. Limites connues et hors périmètre

**Limites connues de la V1** :

- Une coupure de courant ou de Wi-Fi du babyphone ne se voit **qu'en ouvrant l'app** (F-45).
- La **livraison des notifications** par Apple et Google n'est **pas garantie** : économie d'énergie, Android en veille profonde, modes Concentration et Ne pas déranger (d'où le conseil de F-07).
- Sur **iPhone**, le retrait de l'app n'est pas toujours signalé par Apple : l'autre téléphone peut alors ne pas être prévenu (F-37). Le babyphone préviendra quand un téléphone ne s'est pas manifesté depuis longtemps (lot 8). *Amendé le 2026-12-24 (lot 8)* : au lancement d'une Sieste, après 7 jours.
- Le **son du live en arrière-plan**, téléphone verrouillé, n'est pas garanti, surtout sur iPhone : l'usage visé est « je regarde de temps en temps, sinon je reçois une alerte ».
- L'IA reconnaît **un bébé**, pas **ce bébé-là** : un autre enfant qui pleure fort près du micro peut déclencher une alerte.
- Si **internet tombe sur le lieu**, le téléphone ne trouve plus le babyphone au bout d'environ une minute, et les alertes ne partent plus.
- Certains réseaux bloquent le nom du babyphone (protection « DNS rebinding ») : parade sur le téléphone, décrite dans le guide.
- **Pas de live hors du réseau local** : il viendra avec le tunnel WireGuard (V2).

**Hors périmètre de la V1** :

- Live à distance (V2, D18) ; veilleur à la maison (V2, D27) ; berceuse (V2, D40).
- Durée facultative de la Surveillance silencieuse, avec retour automatique en Sieste (piste V2, D108).
- Alertes et courbes de température ; accès invité ; module batterie intégré.
- Enregistrement et replay (D6), parler au bébé (D39), veilleuse intégrée (D42).

---

## 15. Notifications : liste et textes

Les textes sont définis au moment du développement (D88), lot par lot : ceux du lot 3 sont **définitifs** (mention « Définitif »), les autres restent des **exemples provisoires**. Une notification a un **titre** et un **texte** ; l'heure est celle de l'événement, au format `HH:MM`.

*Amendé le 2026-11-26 (lot 3)* : les alertes passent de « Bébé pleure — 14:32 » à un titre « Bébé pleure » et un texte « Entendu à 14:32 », et les messages d'information du lot 3 (destinataire retiré, abonnement invalide, test) prennent leur forme définitive. Ces textes sont écrits par le Pi, puisque l'iPhone affiche le message sans exécuter le code de l'app.

*Amendé le 2026-11-30 (conception du lot 4)* : les messages des modes, du micro et du destinataire réactivé prennent leur forme définitive, validée par l'auteur. « Destinataire réactivé » est un ajout : un téléphone remis parmi les destinataires en est prévenu, comme un téléphone retiré (F-35).

*Amendé le 2026-12-29 (lot 10)* : la ligne « Panne relancée » est remplacée par les messages des pannes de la détection, de l'envoi et de la caméra (textes provisoires, lot 12, tableau de `docs/features/surveillance.md`). Tant que l'heure du Pi n'est pas réglée, aucun texte ne porte d'heure.

| Type | Quand | Texte | Priorité | Statut |
|---|---|---|---|---|
| Alerte pleur | F-17 | Titre « Bébé pleure », texte « Entendu à 14:32 » | Haute | Définitif |
| Alerte gémissement | F-17 | Titre « Bébé gémit », texte « Entendu à 14:32 » | Haute | Définitif |
| Alerte babillage | F-17 | Titre « Bébé babille », texte « Entendu à 14:32 » | Haute | Définitif |
| Alerte rire | F-17 | Titre « Bébé rit », texte « Entendu à 14:32 » | Haute | Définitif |
| Alerte hurlement | F-20 | Titre « Bébé crie », texte « Entendu à 14:32 » | Haute | Définitif |
| Sieste lancée | F-15, F-56 | Titre « Sieste lancée », texte « Alertes actives à 14:32 » (heure de la fin du compte à rebours) | Normale | Définitif |
| Surveillance lancée | F-15, F-56 | Titre « Surveillance silencieuse », texte « Alertes coupées depuis 14:32 » | Normale | Définitif |
| Sieste réactivée | F-14 (retirée, D108) | — | — | Retiré |
| Sieste terminée | F-57 | Titre « Sieste terminée », texte « Plus d'alertes depuis 14:32 » | Normale | Définitif |
| Surveillance terminée | F-57 | Titre « Surveillance terminée », texte « Terminée à 14:32 » | Normale | Définitif |
| Sieste reprise après un redémarrage | F-12 | Titre « Babyphone redémarré », texte « Sieste reprise, alertes actives à 14:32 » | Normale | Définitif |
| Surveillance reprise après un redémarrage | F-12 | Titre « Babyphone démarré en Surveillance », texte « Les alertes restent coupées » | Normale | Définitif |
| Micro en panne | F-59 | Titre « Micro en panne », texte « Les alertes ne fonctionnent plus depuis 14:32 » | Haute (P74) | Définitif |
| Micro rétabli, en Sieste | F-59 | Titre « Micro rétabli », texte « Les alertes fonctionnent à nouveau » | Normale | Définitif |
| Micro rétabli, en Surveillance | F-59 | Titre « Micro rétabli », texte « Tu peux relancer la sieste » | Normale | Définitif |
| Destinataire réactivé | F-34 | Titre « Alertes activées », texte « Tu reçois les alertes du babyphone » | Normale | Définitif |
| Panne relancée | F-44 | « Micro relancé après un incident » | Normale | Exemple |
| Destinataire retiré | F-35 | Titre « Alertes coupées », texte « Tu ne reçois plus les alertes du babyphone » | Normale | Définitif |
| Abonnement invalide | F-37 | Titre « `<nom du téléphone>` ne reçoit plus les alertes », texte « Ouvre Marmotte sur cet appareil pour activer les notifications » (amendé le 2026-12-24, lot 8) | Normale | Définitif |
| Test des notifications | Page de test (lot 3) | Titre « Notification de test », texte « Envoyée à 14:32 » | Normale | Définitif |
| Certificat bientôt expiré | F-44 (D123) | Titre « Certificat bientôt expiré », texte « Laisse le babyphone branché sur un réseau qui a internet » ; au plus une par semaine | Normale | Provisoire (lot 12) |
| Certificat expiré | F-44 (D123) | Titre « Le certificat du babyphone a expiré », texte « L'app ne peut plus s'y connecter » ; au plus une par semaine | Haute | Provisoire (lot 12) |
| Nom pas à jour | F-44 (D123) | Titre « Babyphone difficile à joindre », texte « Son adresse a changé et n'a pas pu être mise à jour » ; une par incident, gardée 10 minutes | Haute | Provisoire (lot 12) |
| Nouvel appareil (amendé le 2026-12-24, lot 8) | F-06 | Titre « Nouvel appareil dans le nid », texte « `<nom>` peut maintenant utiliser le babyphone » | Normale | Provisoire (lot 12) |
| Retour du super admin (lot 8) | F-05 | Titre « Le super admin a appairé un nouvel appareil », texte « `<nom>` » | Normale | Provisoire (lot 12) |
| Appareil retiré ou remplacé (lot 8) | F-08 | Titre « Cet appareil a été retiré du nid », texte « Il ne reçoit plus les alertes du babyphone » | Normale | Provisoire (lot 12) |
| Nid effacé (lot 8) | F-09 | Titre « Le nid a été effacé », texte « Pour utiliser le babyphone, appaire de nouveau cet appareil » | Normale | Provisoire (lot 12) |
| Appareil silencieux (lot 8) | F-37 | Titre « `<nom>` ne donne plus signe de vie », texte « Marmotte n'y a pas été ouverte depuis N jours. Ouvre-la pour vérifier ses alertes. » | Normale | Provisoire (lot 12) |
| Maintenance | F-16 | « Mise à jour en cours » | Normale | Exemple |
| Mise à jour réussie | F-53 | « Mise à jour réussie (version 1.2.0) » | Normale | Exemple |
| Mise à jour annulée | F-54 | « Mise à jour annulée, retour à la version 1.1.0 » | Normale | Exemple |
