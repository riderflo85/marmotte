# Lot 10 : capteur et surveillance — design

> **Statut** : validé par l'auteur le 2026-12-28. Issue : #12. Exigences : F-38 à F-42, F-44 (F-43 est faite au lot 6, F-45 reste acceptée). Décisions de départ : D17, D26, D41, D43, D76, D103, D126 ; P30 à P32, P62. Plan d'exécution : `docs/plans/2026-12-28-lot-10-capteur-surveillance.md`.

## Intention

**Aucune panne ne doit rester silencieuse, et le téléphone ne doit pas sonner pour rien.** Une panne silencieuse est ce qui ferait échouer Marmotte même s'il « marche ». Le lot 10 fait trois choses :

- il répare seul ce qui peut l'être, et prévient les parents quand la réparation ne suffit pas ;
- il montre l'état complet du babyphone, y compris sur le live, là où les parents regardent pendant une sieste ;
- il affiche la température et l'humidité de la chambre.

Aujourd'hui, un programme qui s'arrête est relancé (lot 9), mais un programme **bloqué** ne l'est pas. Une détection qui ne démarre plus laisse seulement « Micro : inconnu » dans l'app : le 2026-12-27, elle est repartie 280 fois en 47 minutes sans que rien ne le dise (entrée 53 du backlog).

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - un programme de Marmotte arrêté **ou bloqué** repart seul, le web compris ;
  - une caméra figée est relancée, **même si quelqu'un regarde le live** (entrée 23) ;
  - une panne qui dure ou se répète est notifiée, y compris quand c'est l'envoi des notifications qui est en panne ;
  - une panne se voit sur l'écran d'état **et** sur le live ;
  - un bouton « Redémarrer le babyphone » quand relancer ne suffit pas ;
  - la température et l'humidité, en couleurs, avec une correction réglable ;
  - la température du babyphone lui-même, discrète, et un avertissement s'il chauffe trop ;
  - une heure du Pi pas encore réglée est dite, et n'est jamais écrite dans une alerte (entrée 8, D126) ;
  - un babyphone **sans internet** le dit dans l'app (promis par `docs/features/reseau.md`).
- **Non-objectifs** :
  - éteindre le Pi, relancer un programme au choix, lire les journaux (entrées 38 et 42) : lot « Administration » (#54) ;
  - un redémarrage du Pi décidé par le babyphone lui-même ;
  - alertes, courbe ou historique de température (D43) ;
  - trouver la cause des gels en 2,4 GHz (entrée 39) ou du micro qui ne s'ouvre pas (entrée 53) : le lot les répare ou les annonce ;
  - prévenir d'une coupure de courant ou de Wi-Fi (F-45), ou d'un web qui ne revient pas ;
  - le style et les textes définitifs : lot 12.
- **Anti-objectifs** :
  - une notification qui dit que les alertes marchent alors qu'elles ne marchent pas, ou l'inverse ;
  - une caméra instable qui fait sonner le téléphone toute la sieste ;
  - une surveillance qui relance sans fin un programme sain, seulement lent à démarrer ;
  - une réparation de la caméra qui coupe sans arrêt le son du live.

## Contraintes

- La file des notifications est vidée par `marmotte-notifications`. La détection n'a de secours que pour ses propres alertes : un message d'information attend tant que ce service est en panne.
- **Service des notifications arrêté, les alertes de pleur partent quand même**, par ce secours, environ 2 s plus tard.
- Ce qui change sans arrêt passe par un fichier de `RUN_DIR`, jamais par la base. Les durées se mesurent avec l'horloge du démarrage, jamais avec l'heure du jour.
- go2rtc envoie l'image **et le son** : le relancer coupe le live de tout le monde quelques secondes.
- `systemctl stop` est un arrêt voulu : systemd ne relance pas. « Arrêté exprès » (critère de F-44) veut dire tué ou bloqué.
- Le Pi n'a pas d'horloge sauvegardée : son heure est fausse après une coupure, jusqu'à la synchronisation par internet.
- L'état ne part vers l'app que s'il change, et au moins toutes les 15 s : une durée qui avance ne doit pas provoquer un envoi par seconde.

## Approches

### Qui surveille et qui répare

| | Pour | Contre |
|---|---|---|
| **1. systemd répare, le web prévient (retenu par l'auteur)** | systemd relance tout programme arrêté ou bloqué, web compris ; peu de code ; déjà prévu par la doc technique (§ 6.3) | Un web qui ne revient pas n'est annoncé par aucune notification |
| 2. Le web fait tout | Tout au même endroit | Un web bloqué n'est relancé par personne ; deux mécanismes de relance se croisent |
| 3. Un service de surveillance à part | Suit D82 ; annonce aussi un web en panne | Un quatrième programme à déployer et à surveiller, qui refait une partie du web |

### Lire le capteur

| | Pour | Contre |
|---|---|---|
| **Le pilote du noyau, `sht3x` (retenu par l'auteur)** | Deux lignes dans `config.txt`, puis un fichier à lire ; aucune dépendance | Un capteur absent au démarrage n'est vu qu'après un redémarrage ; le pilote ne vérifie pas la somme de contrôle |
| Parler au capteur en I²C depuis Python | Capteur rebranché vu tout de suite ; somme de contrôle vérifiée | Une dépendance (`smbus2`) et plus de code |

## Décisions de l'auteur (2026-12-28)

Consignées au journal des décisions (D155 à D161). La première amende F-44, la troisième précise F-42.

1. **Une notification seulement si la panne dure environ 30 s ou se répète.** Une panne vite réparée se lit dans l'app, sans sonner. (Contre « à chaque fois » et « selon la panne ».)
2. **Un bouton « Redémarrer le babyphone »** quand relancer ne suffit pas. (Contre « prévenir seulement » et « le Pi redémarre seul ».) C'est la seule partie du lot « Administration » prise ici.
3. **Le live montre la température et les pannes** ; l'état complet est sur l'écran d'état.
4. **systemd répare, le web prévient.**
5. **Le pilote du noyau** pour le capteur.
6. Le capteur est soudé, pas encore relié au Pi : le lot donne le guide de branchement.
7. **La température du babyphone lui-même** (sa puce) sur l'écran d'état, discrète, jamais sur le live, avec une **indication quand il chauffe trop** (ajout demandé à la validation).

## La réparation

### Les trois programmes de Marmotte

- Chaque programme donne un **signe de vie à systemd** depuis la boucle qui fait son travail : la détection à chaque pas de son, le service des notifications à chaque tour **et pendant qu'il attend ses envois** (tant qu'un envoi se termine au moins toutes les 60 s), le web à chaque tour de sa boucle.
- Sans signe de vie, systemd tue le programme et le relance : au bout de **15 s** pour la détection et les notifications, **30 s** pour le web.
- **Un tour qui échoue est quand même un signe de vie** : une base qui refuse d'écrire ne doit pas faire tuer en boucle des programmes sains, le web compris.
- **Ce délai ne court qu'une fois le programme prêt.** Un démarrage lent (Pi froid, chargement de YAMNet) ne doit jamais provoquer une relance.
- Hors systemd (PC, tests, programme lancé à la main), rien n'est envoyé.
- **Une coupure d'internet n'est pas une panne** : un envoi peut attendre 8 s, et plus longtemps un nom que le DNS ne donne pas. Un tour qui attend ainsi ne doit être ni tué, ni annoncé ; d'où les 60 s ci-dessus.

### La caméra

Deux réparations, selon qu'un parent regarde ou non :

- **Personne ne regarde** : rien ne change. Le web remet le préchargement toutes les 30 s (`PRELOAD_RETRY_S`), ce qui a ramené l'image en environ 1 minute lors de l'essai du 2026-12-21.
- **Quelqu'un regarde** : cette remise ne répare rien, l'image est restée figée 7 minutes. Le web **relance go2rtc** au bout de 10 s de panne **avec un spectateur**. Les relances suivantes attendent 2 min, puis 10 min, puis 30 min à chaque fois, **comptées depuis la relance précédente**, et jamais avant 10 s de panne : une caméra débranchée ne doit pas couper le son du live sans arrêt.
- **Le compte repart à zéro** après **10 minutes** d'image, ou quand plus personne ne regarde **depuis 2 minutes** (une relance coupe elle-même tous les spectateurs un instant). Les gels relevés revenaient toutes les 1 à 3 minutes : un compte remis à zéro plus tôt couperait le son à chaque fois.
- La relance passe par l'API de go2rtc (`restart()`), comme aujourd'hui. Si go2rtc ne répond plus du tout, par `systemctl restart go2rtc`, droit à ajouter à la règle polkit : même espacement, caméra à la demande comprise. Le nombre de spectateurs est alors inconnu, ce qui ne remet pas le compte à zéro.
- **Caméra à la demande** : sinon, relance seulement si quelqu'un regarde.
- **En simulation, la relance est seulement journalisée** : sur le PC, rien ne remettrait go2rtc en route.

### Le micro muet

Rien ne change : « Micro en panne » part au bout de 10 s de silence total, sans relance. Le bouton de redémarrage s'y ajoute.

## Les pannes et les notifications

### Quand une panne est annoncée

Le web suit trois composants de plus que le micro : la **détection**, l'**envoi des notifications** et la **caméra**.

| Composant | En panne quand |
|---|---|
| Détection | Son fichier en direct a plus de 3 s (règle actuelle) |
| Envoi des notifications | Son dernier tour **réussi** a plus de 10 s, d'après un nouveau fichier de `RUN_DIR` (un tour qui attend ses envois compte comme réussi) |
| Caméra | `failed` (règle actuelle) |

- **Annoncée** si elle dure **30 s**, ou à la **troisième panne en 10 minutes**.
  *Amendé le 2026-12-29* : 40 s (mesure ci-dessous).
- Seulement **en service** (compte à rebours, Sieste, Surveillance). Une panne qui dure déjà quand un parent lance un mode est annoncée tout de suite.
- Rien pendant le démarrage du babyphone, ni pendant la maintenance, ni dans les 30 premières secondes du web.
- **Une détection « instable » qui s'arrête 30 s est annoncée une seconde fois**, « en panne » : sinon le dernier message lu serait plus rassurant que la réalité. L'inverse ne sonne pas. Pour la caméra et l'envoi, un seul message par incident : les alertes partent toujours.
- **« Rétabli » seulement si la panne a été annoncée** : après 1 minute de marche continue si c'est la seule panne des 10 dernières minutes, sinon après 10 minutes sans panne. Les répétitions se comptent toujours sur les 10 dernières minutes : un « rétabli » ne les efface pas. Sans cela, une caméra qui se fige toutes les 3 minutes sonnerait deux fois par gel, toute la sieste ; ici, elle se tait après le deuxième gel. Terminer la sieste ne met pas fin à l'incident, comme pour le micro.
- **Un programme bloqué une fois puis relancé par systemd ne doit pas être annoncé pour sa durée** (la répétition, elle, compte toujours) : il doit être revenu au moins 10 s avant l'annonce. Si les temps de démarrage mesurés sur le Pi ne le permettent pas, c'est le seuil de 30 s qui monte (45 s au plus). *Mesuré le 2026-12-28* : la détection met 9,9 s à démarrer, Pi froid ; le seuil est donc de **40 s**, partout où ce document dit 30 s pour l'annonce d'une panne.
- **Le web suit les pannes avant toute écriture en base** : sinon, sur une carte qui refuse d'écrire, chaque tour échouerait avant de les voir.
- **Une panne, un seul message.** Une détection arrêtée rend le micro inconnu : seule la panne de la détection est annoncée, au démarrage du babyphone aussi, où part aujourd'hui « Micro en panne ». Si le micro se révèle muet au retour de la détection, « Micro en panne » prend la suite et « Détection rétablie » ne part pas.
- **Une caméra dont la panne est acceptée** (« J'ai compris ») n'est pas notifiée.
- Un web qui redémarre n'annonce pas deux fois la même panne, et n'oublie pas d'annoncer son retour : ce qui a été annoncé est gardé en base, comme `mic_failure_notified`.

### Textes

Provisoires jusqu'au lot 12.

| Quand | Titre | Texte | Priorité |
|---|---|---|---|
| Détection en panne | « Détection en panne » | « Les alertes ne fonctionnent plus depuis 14:32 » | Haute |
| Détection instable (3 fois) | « Détection instable » | « Elle s'arrête souvent : des pleurs peuvent être manqués » | Haute |
| Détection rétablie, en Sieste ou pendant le compte à rebours | « Détection rétablie » | « Les alertes fonctionnent à nouveau » | Normale |
| Détection rétablie, sinon (en Surveillance, les alertes sont coupées) | « Détection rétablie » | « Tu peux relancer la sieste » | Normale |
| Envoi en panne ou instable | « Envoi des notifications en panne » | « Les alertes de pleur passent par le secours », ou « Les alertes ne partent plus » si la détection ou le micro est aussi en panne à ce moment-là, et déjà annoncé | Haute |
| Envoi rétabli | « Notifications rétablies » | « Tout fonctionne à nouveau » | Normale |
| Caméra en panne | « Caméra en panne » | « Plus d'image depuis 14:32 » | Normale |
| Caméra instable | « Caméra instable » | « L'image se coupe souvent » | Normale |
| Caméra rétablie | « Caméra rétablie » | « L'image est revenue » | Normale |

*Amendé le 2026-12-29 (relecture finale)* : les alertes de pleur n'existent que pendant une Sieste, et le message de l'envoi part aussi en Surveillance et pendant le compte à rebours ; l'app l'affiche aussi hors service. Il dit donc « Pendant une Sieste, les alertes de pleur passent par le service de secours » ; la même phrase vaut pour « Choix faits à la conception », plus bas.

« Tout fonctionne à nouveau » n'est envoyé que si rien d'autre n'est en panne ; sinon, « Les notifications partent à nouveau ». De même, « Les alertes fonctionnent à nouveau » (détection **ou** micro rétabli) attend que ni la détection ni le micro, test raté compris, ne soit encore en panne.

### Quand c'est l'envoi qui est en panne

Tant que le service des notifications est en panne, **le web envoie lui-même ce qui attend dans la file**, avec le code d'envoi existant et sous son propre nom d'expéditeur. Tous les messages passent, pas seulement celui qui annonce la panne.

- Il ne prend que ce qui attend depuis 2 s, comme le secours de la détection : la réservation existante empêche les doublons.
- L'envoi se fait hors de la boucle du web, qu'un serveur lent ne doit pas retarder.
- Il s'arrête dès qu'un tour du service réussit de nouveau.
- **Base qui refuse d'écrire** (carte SD pleine ou abîmée) : un tour qui n'a rien à envoyer n'écrit rien et réussirait. Le service **écrit donc réellement une petite ligne en base, au plus une fois par minute** ; tant que cette écriture échoue, aucun tour n'est réussi, et l'envoi est en panne. Aucune notification ne peut le dire, puisque la file est dans cette base : **l'app le montre**, avec le bouton de redémarrage. Les alertes de pleur partent par le dernier recours de la détection, qui n'écrit rien.

## Le bouton « Redémarrer le babyphone »

- **Affiché** quand la détection, l'envoi des notifications ou le micro (muet) est en panne depuis 40 s (30 s avant la mesure du 2026-12-28), **ou instable**, en service ou non : le 2026-12-27, la panne est arrivée au démarrage. Jamais pour la caméra seule, ni pour un micro en panne à cause d'un test raté, qu'un redémarrage n'efface pas.
- **Pour tous les appareils du nid**, après confirmation : « Le live sera coupé, jusqu'à 2 min 30. » En service, la fenêtre ajoute que la Sieste (ou la Surveillance) reprendra seule.
- Le babyphone **refuse** la demande si aucune de ces pannes n'est en cours, ou pendant la maintenance. L'état dit à l'app si le bouton est permis.
- Le redémarrage est **propre**, jamais une coupure : le web le demande à systemd. Une règle polkit donne ce droit, et lui seul, à l'utilisateur de Marmotte, même quand une session SSH est ouverte.
- **Après**, rien de nouveau : le mode en service reprend, « Babyphone redémarré » part (ou la panne, si elle est toujours là). L'alarme de l'app sonne si le babyphone n'est pas revenu en 2 minutes, et c'est voulu.
- En simulation, le bouton fait un redémarrage simulé.

## La température et l'humidité

- **Une mesure par minute, tout le temps**, dès le démarrage du web, et pas seulement en Sieste et en Surveillance : on voit la température avant de coucher le bébé. Rien n'est gardé en base.
  *Amendé le 2026-12-29* : toutes les **55 s**, ici et pour la puce ; à 60 s, une mesure ratée affichait « Capteur indisponible » un instant.
- **Correction** (`temperature_offset_c`, déjà en base) : de −5 à +5 °C par pas de 0,1, dans les Réglages, à côté de la température affichée pour comparer avec un thermomètre. Elle agit tout de suite, sans attendre la mesure suivante. L'humidité n'est pas corrigée.
- **Couleurs**, sur la valeur corrigée et arrondie au dixième (température) ou à l'unité (humidité), celle qui est affichée :

| | Vert | Jaune | Orange |
|---|---|---|---|
| Température | de 18,0 à 20,0 °C | de 16,0 à 17,9, et de 20,1 à 22,0 °C | sous 16,0 ou au-dessus de 22,0 °C |
| Humidité | de 40 à 60 % | de 30 à 39, et de 61 à 70 % | sous 30 ou au-dessus de 70 % |

- La couleur n'est jamais seule : une marque ou un mot la double (NF-09).
- **« Mesuré à 14:32 »** : le babyphone donne l'âge de la mesure, le téléphone en calcule l'heure. Elle reste juste si l'heure du Pi est fausse.
- **« Capteur indisponible »**, en gris, quand la dernière bonne mesure a 2 minutes, ou s'il n'y en a jamais eu. Pas de notification, pas de relance. Une valeur impossible pour ce capteur (hors de −40 à 125 °C, 0 % ou moins, plus de 100 %) compte comme une mesure ratée, température et humidité ensemble. *Précisé le 2026-12-28 après l'essai sur le Pi* : une ligne coupée peut se lire −45 °C et 0 %, sans erreur du pilote.
- **Sources des seuils** : [sante.fr (mpedia)](https://www.sante.fr/comment-coucher-votre-bebe-pour-lui-assurer-confort-et-securite), « entre 18 et 20 degrés » pour la chambre du bébé ; [sante.fr (RecoSanté)](https://sante.fr/comment-limiter-lhumidite-dans-son-logement), « entre 40 % et 60 % » pour un logement. La première page donne 40 à 50 % pour la chambre du bébé : les seuils de F-39 sont gardés. Les bornes jaunes et orange sont un choix du projet.

## La température du babyphone

La puce du Pi mesure sa propre température ; Linux la donne dans un fichier, sans rien à brancher.

- **Une mesure par minute**, avec celle de la chambre, même sans capteur. Affichée au degré, sans correction.
- **Discrète** : une petite ligne grise en bas de l'écran d'état, « Babyphone : 52 °C », pour tous les appareils. Jamais sur le live. Rien quand la mesure manque ou a 2 minutes.
- **À partir de 80 °C**, un avertissement sur l'écran d'état : « Le babyphone chauffe trop », avec la température et le conseil de dégager ses aérations. Pas de notification.
- **Pourquoi 80 °C** : c'est là que le Pi ralentit son processeur, et à 85 °C il ralentit aussi sa puce graphique ; atteindre cette limite ne l'abîme pas ([documentation de Raspberry Pi](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html), « Frequency management and thermal control »). Les essais du projet sont restés entre 32 et 52 °C.

## L'heure pas encore réglée

- Le babyphone sait si son heure a été synchronisée depuis le démarrage.
- **Écran d'état** : « Le babyphone n'est pas encore à l'heure ».
- **Tout texte de notification qui contient une heure a une version sans heure.** Une alerte garde son titre, et son texte devient « L'heure du babyphone n'est pas encore réglée ». Les autres messages perdent leur « à 14:32 » ou « depuis 14:32 ». Pour une Sieste lancée ou reprise, l'heure est celle de la **fin du compte à rebours** : le texte devient « Alertes actives à la fin du compte à rebours », jamais « alertes actives » tout court.
- **L'heure d'une panne est calculée quand le message est écrit** : l'heure actuelle moins la durée de la panne. Une panne commencée avant la mise à l'heure garde ainsi une heure juste.
- Cela vaut pour les trois programmes qui écrivent des notifications, le dernier recours de la détection compris.

## Le babyphone sans internet

Un Wi-Fi connu mais sans internet compte aujourd'hui comme bon : aucune alerte ne peut partir, et rien ne le dit. Aucune notification ne peut le dire non plus ; **l'app**, elle, le peut.

- Le test d'internet du lot 9 ne tourne que câble branché. Il tourne aussi **en Wi-Fi seul**, au même rythme (30 s), vers les serveurs déjà contactés, aucun nouveau (D11). Dans ce cas, il **ne touche pas aux routes** : le test actuel en Wi-Fi modifie d'abord celle du câble, et répondrait « pas d'internet » si cet ordre échoue, câble débranché.
- Après **trois tests ratés de suite** (environ 90 s) sur la liaison utilisée, un grand avertissement sur l'écran d'état et sur le live : « Le babyphone n'a pas internet : aucune alerte ne peut partir. »
- La Sieste n'est **pas** refusée : un test qui se trompe ne doit pas empêcher une sieste.
- Sans aucun serveur à tester, rien n'est dit.

## Ce que montre l'app

### L'écran d'état

```
Sieste en cours
✓ Micro : ok      ✓ IA : active
✓ Caméra : ok     ✓ Réseau : ok
● 19,4 °C   ● 48 %   mesuré à 14:32
Détection relancée à 14:10

Babyphone : 52 °C
```

- **IA** : active, arrêtée ou inconnue (au démarrage). L'indicateur change dès que la détection s'arrête ; le grand avertissement attend 30 s, comme la notification.
- **Caméra** : « Dernière image il y a 40 s » s'y ajoute seulement quand l'image n'arrive plus. F-42 demandait l'âge en permanence : un âge de 0 s n'apprend rien.
- **« Détection relancée à 14:10 »** : la dernière panne réparée, quel que soit le composant, pendant 12 heures. Elle est oubliée si le web redémarre.
- **Envoi des notifications** : pas d'indicateur quand tout va bien, un avertissement quand il est en panne.
- Hors service, les pannes se voient ici, sans notification.

### Le live

```
┌───────────────────┐      ┌───────────────────────────┐
│ Sieste en cours   │      │ Sieste en cours           │
│ ● 19,4 °C  ● 48 % │      │ ⚠ Micro en panne.         │
│      (bébé)       │      │ Les alertes ne peuvent    │
│                   │      │ pas partir.               │
└───────────────────┘      └───────────────────────────┘
```

- **Quand tout va bien** : le mode, la température et l'humidité, rien d'autre. Un capteur indisponible n'y affiche rien.
- **En panne** : l'avertissement en grand, avec les mêmes mots que l'écran d'état, et le bouton de redémarrage quand il est permis. Sont concernés le micro, la détection, l'envoi des notifications et l'absence d'internet. Les pannes de la caméra gardent les messages du live actuel.
- **« Les alertes continuent. »**, dans les messages actuels du live et de la caméra, ne s'affiche plus quand la détection ou le micro est en panne, ni sans internet : l'écran dirait une chose et son contraire. Une panne de l'envoi seul ne le retire pas, puisque le secours prend le relais.
- L'avertissement ne cache ni le visage du bébé au centre, ni les boutons. Cela règle la partie « micro » de l'entrée 32 du backlog.

## L'état du babyphone (API)

`StateOut` gagne l'état de la détection et celui de l'envoi des notifications, la température et l'humidité (valeur corrigée, couleur, âge de la mesure), la température du babyphone et s'il chauffe trop, l'âge de la dernière image, l'heure réglée ou non, internet présent ou non, la dernière panne réparée et le droit de redémarrer. Les couleurs sont calculées par le babyphone : une seule définition des seuils.

Les âges s'ajoutent aux durées que le flux d'état ne compare pas (`comparable`), et partent frais avec chaque envoi.

Une route s'ajoute : `POST /api/reboot`, pour un appareil appairé. `openapi.json` et le client généré suivent (`just api`).

## Le Pi

- `config.txt` : `dtparam=i2c_arm=on` et `dtoverlay=i2c-sensor,sht3x` (adresse 0x44), posées par `prepare-pi.sh`, qui demande déjà un redémarrage quand ce fichier change.
- Les trois unités systemd reçoivent leur chien de garde ; `just deploy`, qui vérifie qu'aucun service n'a été relancé, doit continuer de marcher.
- La règle polkit gagne deux droits : relancer `go2rtc`, et redémarrer le Pi.
- **Branchement** du SHT31-D, Pi éteint et débranché : VIN sur la broche 17 (3,3 V, la broche 1 sert au micro), GND sur la broche 9, SDA sur la broche 3 (GPIO 2), SCL sur la broche 5 (GPIO 3). **Jamais sur 5 V** (broches 2 et 4). Le guide a un schéma, une vérification avant de rallumer et une lecture de contrôle.

## Sur le PC

- Le capteur, le redémarrage du Pi et l'heure réglée sont derrière une interface avec une version simulée (P63), pilotée par `manage.py simulate` : température et humidité, capteur débranché, température du babyphone, heure réglée ou non. Internet se simule déjà par le câble ; il faut pouvoir le faire en Wi-Fi.
- Les règles des pannes (durée, répétition, retour, service, démarrage) sont une **fonction pure**, testée sans attendre, comme celle du réseau.

## Essai sur le Pi, avant le code qui en dépend

Première tâche du plan, à la main. Résultats dans `docs/plans/resultats-tests-prealables.md`.

| Question | Si la réponse est non |
|---|---|
| Le pilote `sht3x` donne-t-il une température et une humidité plausibles ? | Vérifier le branchement et l'adresse (0x45) ; sinon lecture en I²C depuis Python, retour vers l'auteur |
| Capteur débranché puis rebranché à chaud : la lecture rend-elle une erreur, puis revient-elle ? | Documenter qu'il faut redémarrer |
| Un `rpicam-vid` suspendu (`kill -STOP`), avec un live ouvert, est-il remplacé par une relance de go2rtc ? | `systemctl restart go2rtc` |
| Combien de temps met chaque programme à être prêt, Pi froid ? | Ajuster les délais du chien de garde |
| L'utilisateur de Marmotte peut-il redémarrer le Pi par polkit, depuis un service, une session SSH ouverte ? | Arrêt : retour vers l'auteur |
| Le fichier de la température de la puce se lit-il sans droit particulier, et suit-il `vcgencmd measure_temp` ? | `vcgencmd` |
| Quel signe dit que l'heure est synchronisée (`timedatectl`, ou le fichier de `systemd-timesyncd`) ? | L'autre des deux |

## Tests automatiques

- **Pannes** : 29 s et 30 s ; trois pannes en 10 minutes, et deux ; hors service ; panne antérieure au lancement ; démarrage, maintenance et web relancé ; détection arrêtée puis micro muet ; instable puis en panne, et l'inverse ; caméra acceptée ; chaque « rétabli » ; une caméra qui se fige 1 minute toutes les 3 minutes donne au plus trois messages (« en panne », « rétablie », « en panne »), puis plus rien tant que les gels continuent.
- **Envoi** : service arrêté, le web envoie tout ce qui attend, sans doublon quand le service revient au même moment ; une coupure d'internet ne passe pas pour une panne du service ; une base qui refuse d'écrire se voit dans l'état et ne fait tuer aucun programme.
- **Signe de vie** : envoyé par la boucle qui travaille, jamais par un fil à part ; rien hors de systemd ; `systemd-analyze verify` sur les unités (déjà dans la CI).
- **Caméra** : l'espacement des relances avec un spectateur, sa remise à zéro (jamais par la relance elle-même), le préchargement sans spectateur, à la demande, en simulation.
- **Redémarrage** : refusé sans panne et en maintenance ; route fermée à un appareil non appairé.
- **Capteur** : lecture, erreur, valeur impossible, capteur absent ; chaque borne de couleur, avec la correction ; température du babyphone à 79 et 80 °C, et sans capteur.
- **Heure** : chaque texte avec et sans heure, dernier recours compris.
- **Flux d'état** : un âge qui avance ne provoque pas d'envoi.
- **Front** : indicateurs, avertissements sur les deux écrans, confirmation, réglage de la correction. **Playwright** : une panne visible sur le live, puis le redémarrage.
- **`hardware`** : lecture du vrai capteur.

## Livrable sur le vrai matériel

En Sieste, un iPhone destinataire, le live ouvert :

1. Détection tuée une fois (`kill -9`) : elle repart, l'app dit « Détection relancée », **aucune notification**.
2. Détection suspendue (`kill -STOP`) : elle est relancée.
3. Détection tuée trois fois en 10 minutes : « Détection instable » arrive.
4. Micro rendu impossible à ouvrir : « Détection en panne » arrive, le bouton apparaît, le redémarrage ramène la Sieste.
5. Service des notifications bloqué pour de bon : le message arrive par le web, et une alerte de pleur arrive aussi.
6. Web suspendu : il est relancé, la Sieste continue.
7. `rpicam-vid` suspendu, live ouvert : l'image revient seule.
8. Capteur : la valeur suit chaque minute ; débranché, il passe en gris en moins de 2 minutes ; la correction agit.
9. Pi démarré sans internet : « pas encore à l'heure » et « pas internet » s'affichent, puis disparaissent quand internet revient.

## Documentation à mettre à jour

- Nouveaux : `docs/features/surveillance.md`, `docs/features/temperature.md`, `docs/runbooks/brancher-le-capteur.md`, `docs/runbooks/tester-la-surveillance.md`.
- `docs/fonctionnel/specs-fonctionnelles.md` : F-38 (mesure permanente), F-39 (sources), F-40, F-41, F-42, F-44, § 15 (mentions datées).
- `docs/technique/choix-techniques-et-architecture.md` : § 6.3, § 12, § 14 (pilote du noyau).
- `docs/features/` : `modes-et-etat.md` (dont « Le lot 10 surveillera le web » : il est relancé, pas annoncé), `live.md`, `notifications.md`, `reseau.md`, `app.md`, `detection-des-pleurs.md`.
- `CLAUDE.md`, `backend/README.md`, `frontend/README.md`, plan directeur (lot 10).
- Backlog : entrées 8 et 23 (réglées), 32 (partie « micro »), 42 (le bouton est fait, le reste au lot « Administration »), 53 (annoncée et réparable, cause inconnue).

## Laissé au constructeur

- Le découpage des modules et les noms des schémas, des champs et des types de notification.
- La forme du signe de vie des notifications, et la façon de dire à systemd qu'un programme est prêt.
- La forme de ce qui est gardé en base pour les pannes annoncées.
- Le placement exact des avertissements sur le live, et les textes, provisoires.

## Choix faits à la conception, à relire

Proposés dans ce document sans avoir été discutés un à un :

- **l'avertissement « pas internet »** dans l'app : promis par la doc du lot 9, jamais discuté pour ce lot ;
- « se répète » = 3 pannes en 10 minutes (annoncé dans la discussion), et les délais du « rétabli » ;
- les délais du chien de garde (15 et 30 s) et l'espacement des relances de la caméra ;
- un second message quand une détection « instable » s'arrête pour de bon ;
- une carte SD qui refuse d'écrire dite dans l'app, comme une panne de l'envoi ;
- « Envoi des notifications en panne » dit que les alertes de pleur passent par le secours, puisque c'est vrai, et reste urgente ;
- le web envoie **toute** la file quand le service est en panne, pas seulement le message de la panne ;
- le bouton de redémarrage aussi pour un micro muet et pour l'envoi des notifications, mais pas pour un test de micro raté ;
- l'âge de la dernière image seulement quand elle n'arrive plus ;
- la dernière panne réparée affichée 12 heures ;
- la correction par pas de 0,1 °C ;
- le texte d'une alerte sans heure.

## Reports et risques connus

- **Un web qui ne revient pas** n'est dit par aucune notification. L'app ouverte affiche « Le babyphone ne répond pas » et sonne au bout de 2 minutes ; les alertes de pleur partent toujours.
- **Une carte SD qui refuse d'écrire** n'est dite que dans l'app ouverte, par aucune notification ; les alertes de pleur partent toujours. Si elle refuse déjà d'écrire **à l'allumage**, la base peut ne pas s'ouvrir du tout : l'app dit alors seulement que le babyphone ne va pas bien.
- **Une panne de moins de 30 s peut faire manquer un pleur bref**, sans notification : c'est le prix de la décision 1. Elle se lit dans l'app.
- **En 2,4 GHz, la caméra peut se figer de nouveau** juste après sa relance : elle sonne pour les deux premiers gels au plus, puis se tait tant qu'ils continuent.
- **Une valeur fausse mais plausible** du capteur peut s'afficher une minute, le pilote ne vérifiant pas la somme de contrôle.
- **Le boîtier fermé (lot 14) chauffera plus** que les essais : la température du babyphone servira à le vérifier.
- **La chaleur du Pi fausse la mesure** tant que le capteur n'a pas sa place dans le boîtier (lot 14) : la correction sert à cela.
- **Redémarrer sur un partage d'iPhone** peut laisser le babyphone sans réseau (entrée 59).
