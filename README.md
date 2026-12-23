# VoxShift — voice changer IA en temps réel

Ta voix passe par un modèle IA (RVC) sur ta carte graphique, puis ressort dans un
**micro virtuel**. Discord, Fortnite et OBS prennent ce micro comme s'il était réel.

```
Ton micro ──► VoxShift (RTX) ──► CABLE Input ══► « CABLE Output » = micro dans Discord / Fortnite / OBS
                                 └──► ton casque (optionnel, pour t'entendre)
```

---

## VoxShift 2.0

- **Nouvelle interface** : une carte par voix, plusieurs thèmes, et une onde qui montre ton micro et la voix envoyée.
- **Changement de voix sans blanc** quand la voix est déjà prête. **Couper tout** (Ctrl + Alt + M) coupe la voix et les sons d'un coup.
- **Égaliser** met toutes tes voix au même volume : parle quelques secondes avec une voix, puis clique dessus.
- **M'entendre** et **Mon retour** : écoute-toi dans ton casque, au volume que tu veux. Les autres n'entendent aucune différence.
- **Anti-bruit micro** refait : il apprend le bruit pendant tes silences, sans faire trembler ni baisser ta voix.
- **Importer des fichiers** pour créer une voix à partir d'audios ou de vidéos que tu as déjà.

- **Mes voix** propose les favoris, la recherche et les avatars. Ctrl + Alt + V ouvre la roue de sélection.
- **Micro et voix** permet de comparer cinq secondes avant et après conversion. Pour calibrer, démarre le moteur puis parle pendant 15 secondes avec des pauses. Une référence vocale permet aussi d'estimer la hauteur et le formant.
- **Mode jeu** propose des profils par application et la transformation par maintien de touche (F6 par défaut). Garde la protection de la voix originale activée pour couper la sortie quand la conversion est désactivée.
- **Entraînement** permet de contrôler les prises, de préparer une file et de reprendre une session. Le score de validation sert à comparer les étapes d'un même entraînement. Écoute les aperçus pour juger la ressemblance.
- **Atelier audio** convertit les fichiers hors ligne. La vidéo nécessite FFmpeg. La première isolation de voix télécharge les poids de séparation.
- **Performances** affiche des mesures locales. Le délai réseau de Discord reste hors de cette estimation.
- **Télécommande** fonctionne sur demande en HTTP non chiffré. Utilise uniquement un réseau privé de confiance et ferme la session après usage.

## 1. Installation (une seule fois)

Il faut Windows 10 (2004) ou 11, une carte graphique NVIDIA et environ 8 Go libres.
Aucune voix n'est fournie.

**Le plus simple :** télécharge
**[VoxShift-Setup.exe](https://github.com/kirawssss/VoxShift/releases/latest/download/VoxShift-Setup.exe)**, lance-le et clique
sur Installer. Comme le fichier n'est pas signé, Windows peut afficher « Windows a protégé votre ordinateur » :
clique sur *Informations complémentaires*, puis *Exécuter quand même*.

**À la main :** télécharge `VoxShift-vX.Y.Z.zip` dans [la dernière version](https://github.com/kirawssss/VoxShift/releases/latest),
décompresse-le dans un dossier sans accent (pas dans « Program Files »), puis :

1. Double-clique sur **`Installer VoxShift.bat`**. Compte 10 à 15 min : il installe Python 3.12 si besoin,
   télécharge PyTorch (~3 Go) et les modèles de base, puis crée une icône **VoxShift** sur le Bureau et dans
   le menu Démarrer. Il installe aussi **VB-Cable** (le micro virtuel) s'il manque :
   clique **Oui** quand Windows demande l'autorisation, puis **Installer** si Windows parle d'un « logiciel de périphérique ».
   À la fin, il doit afficher `GPU : NVIDIA GeForce RTX 5060`.
2. **Redémarre le PC** si VB-Cable vient d'être installé.

VB-Cable seul : double-clique sur `Installer VB-Cable.bat`.

Pour désinstaller : `Desinstaller VoxShift.bat` (tes voix, tes sons et tes réglages sont conservés).

### Mises à jour

VoxShift regarde s'il existe une nouvelle version au lancement, puis toutes les 6 heures. Il la télécharge en fond et
l'installe quand tu fermes l'appli, ou tout de suite avec le bouton vert en haut. Si la nouvelle version ne démarre pas,
l'ancienne est remise. Tes voix, tes sons, tes enregistrements et tes réglages ne sont jamais touchés.
Pour désactiver : page **Performances**, carte « Mises à jour ».

## 2. Ajouter des voix

Chaque voix = un dossier dans `models/` :

```
models/
  NomDeLaVoix/
    NomDeLaVoix.pth        ← obligatoire
    added_xxx.index        ← optionnel mais conseillé (meilleure ressemblance)
```

Tu trouves des modèles RVC v2 tout faits sur des sites comme voice-models.com ou weights.gg.
Ne prends pas les fichiers `trained_xxx.index`, seulement les `added_xxx.index`.
Clique sur **↻ Actualiser** dans l'appli pour les voir apparaître.

## 3. Utilisation

1. Lance **VoxShift** depuis l'icône du Bureau (ou `VoxShift.exe` dans son dossier). Si ça plante, utilise `start.bat` pour voir l'erreur
   (ou lis `voxshift.log`).
2. **Micro** : ton vrai micro. **Sortie** : `CABLE Input (VB-Audio Virtual Cable)` (sélectionnée toute seule si elle existe).
   **Casque** : ton casque, si tu veux t'entendre.
3. Choisis une voix → **DÉMARRER**. Le premier lancement met quelques secondes.
4. Dans **Discord** : Paramètres → Voix et vidéo → Périphérique d'entrée = **CABLE Output**.
   Désactive la *suppression de bruit* de Discord (Krisp) et la *sensibilité automatique* : elles abîment la voix IA.
5. Dans **Fortnite** : Réglages → Audio → Chat vocal → Périphérique d'entrée = **CABLE Output**.
6. Dans **OBS** : Source « Capture audio entrante » → **CABLE Output**.
   Retire ton vrai micro de la scène, sinon on entend les deux voix.

7. Dans **Performances**, clique sur **Optimiser automatiquement**. Le test utilise la voix IA et tient compte des pics de calcul. Refais un essai en jeu si le son craque.
8. Dans **Micro et voix**, clique sur **Test A/B · 5 s** : tu parles, puis tu t'entends avec la voix IA dans ton casque.

### Anti-écho casque (bêta)

Dans **Micro et voix**, coche **Anti-écho casque**, puis redémarre la voix. Utilise le même casque comme sortie multimédia Windows par défaut et comme sortie Discord. Choisis ton micro physique dans VoxShift, **CABLE Input** comme sortie VoxShift et **CABLE Output** comme entrée Discord.

L’application analyse en mémoire le son de la sortie Windows par défaut pour atténuer les fuites courtes du casque avant la conversion IA. Aucun son de référence n’est enregistré sur disque. Si la capture échoue, le micro reste transmis sans correction. Après un changement de périphérique, redémarre la voix. Le résultat dépend du casque et du routage.

Lors du remplacement d’une voix entraînée, les anciens fichiers du modèle sont conservés dans le dossier local `voice_backups`.


### Raccourcis (même en jeu, modifiables)

| Touche | Action |
|---|---|
| F8 | Voix IA ↔ vraie voix (ta vraie voix passe toujours par le câble) |
| F9 / F7 | Voix suivante / précédente. Court silence seulement si la voix n'a pas encore été préparée |
| F10 | Coupe tous les sons du soundboard |
| Ctrl + Alt + M | Coupe tout, voix et sons |

Chaque voix retient ses propres réglages (hauteur, ressemblance, etc.) :
quand tu changes de voix, ses réglages reviennent tout seuls.

### Soundboard

Mets tes `.mp3`, `.wav` ou `.ogg` (par exemple tes clips TrollBoard) dans le dossier `sounds`,
puis clique sur Actualiser dans la page **Soundboard**.
- **Clic** : le son part dans le micro virtuel, donc tes potes l'entendent en vocal, mélangé à ta voix.
- **Clic droit** : choisir un raccourci pour ce son (ex. `ctrl+1`).
- Le soundboard marche quand la voix est démarrée.

**Overlay** : petite pastille en haut de l'écran (vert = voix IA, rouge = vraie voix, plus la latence).
Elle ne s'affiche au-dessus de Fortnite qu'en mode **plein écran fenêtré**. En plein écran exclusif, le jeu la cache.

### Réglages

| Réglage | À quoi ça sert |
|---|---|
| Hauteur | Demi-tons. Homme → voix de femme : +8 à +12. Femme → homme : −8 à −12. |
| Ressemblance (index) | Plus c'est haut, plus tu sonnes comme la voix cible, mais l'articulation devient moins nette. 40 à 70 % en général. |
| Dynamique du modèle | Bas = suit le volume de ta voix (plus stable). 30 % est un bon départ. |
| Seuil silence | Coupe le bruit de fond (clavier, ventilo). Vers -50 dB en général. Trop haut, il coupe ta voix quand tu parles doucement. |
| Formant | Change le timbre (voix plus enfantine ou plus grosse). |
| Détection de la voix | `rmvpe` = meilleure qualité, `fcpe` = plus léger. |
| Taille de bloc / Contexte | Réglés par « Optimiser ». Si la charge dépasse 90 %, augmente la taille de bloc. |

**Latence** : elle s'affiche en direct dans l'appli et sur l'overlay. Les CUDA Graphs (accélération GPU)
sont activés tout seuls sur ta RTX. Sur une RTX 5060, vise environ 200 à 300 ms après « Optimiser ».
Pour gagner encore : API audio *Windows WASAPI* et *WASAPI exclusif*. Avec ce mode, le micro est réservé à VoxShift.

> En jeu, Fortnite et l'IA se partagent la carte graphique. Si ça craque, limite les FPS du jeu
> (par exemple 144) ou passe en `fcpe`.

## 4. Créer une voix dans VoxShift

Page **Entraînement** :

1. Donne un nom, choisis l'application à capter (Brave, Firefox, Discord…) et clique sur **Enregistrer**.
   Seul le son de cette application est pris. Dans un navigateur, **tous les onglets** sont captés :
   garde un seul onglet avec du son.
2. Enregistre 10 min ou plus d'une seule personne, sans musique, en une ou plusieurs prises.
   **Tu as déjà des fichiers ?** Clique sur **Importer des fichiers** (plusieurs à la fois possible) ou glisse-les sur la page :
   mp3, wav, flac, ogg, m4a, aac, wma, opus, ou le son d'une vidéo mp4, mkv, webm, mov, avi. Les originaux ne sont pas modifiés.
   Le bouton « Enregistrements » ouvre le dossier, pour supprimer une prise ratée.
3. Coche l'accord, choisis la qualité et clique sur **Créer la voix**. La durée dépend du GPU, du lot et de la longueur des extraits. Ferme tes jeux pendant ce temps.
   La première fois, le modèle de départ est téléchargé.
4. La voix apparaît dans ta liste, prête à l'emploi.

**Reprendre un entraînement :** « Arrêter et garder » crée la voix avec ce qui est déjà appris. Plus tard, remets le même nom et
clique sur **Reprendre** : ça repart au même point, même après avoir fermé l'appli. Tu peux aussi continuer une voix terminée en
choisissant une qualité plus haute, avec de nouveaux enregistrements si tu en as ajouté. Une sauvegarde est faite toutes les
10 min en cas de coupure. Elle prend environ 1,3 Go par voix dans `training/checkpoints` : supprime le dossier d'une voix quand
tu ne veux plus la continuer (la voix elle-même reste utilisable).

Uniquement ta voix ou celle d'une personne qui est d'accord.

## 4 bis. Entraîner avec Applio (autre méthode)

1. **Enregistre 10 à 30 min** de voix : parle normalement, sans musique, sans écho, sans bruit (micro proche, pièce calme).
   Varie le ton (calme, énervé, rire, question…).
2. Lance **`training/preparer_dataset.bat`** : glisse le dossier de tes audios et donne un nom (ex. `MaVoix`).
   Le script nettoie, découpe et range tout dans `training/dataset/MaVoix/`.
3. Installe **Applio** (gratuit, avec interface) : github.com/IAHispano/Applio → Releases → version Windows.
   C'est l'outil le plus simple pour entraîner sur une RTX 50xx.
4. Dans Applio, onglet **Train** :
   - Model name : `MaVoix`, Dataset path : le dossier `training/dataset/MaVoix`
   - Sample rate : **40k**, Pitch guidance : activé, F0 : **rmvpe**
   - Vocoder : **HiFi-GAN** (obligatoire : les autres ne marchent pas dans VoxShift)
   - Preprocess → Extract → Train (≈ 200 à 300 epochs, batch 8, compte 1 à 3 h) → **Generate Index**
5. Dans le dossier `logs/MaVoix` d'Applio, récupère le dernier `.pth` et le `.index`,
   puis mets-les dans `VoxShift/models/MaVoix/`. Clique sur Actualiser : ta voix est là.

Tu peux entraîner ta propre voix ou celle d'un pote. Dans ce cas, il faut son accord,
et pas d'imitation de quelqu'un pour tromper ou arnaquer.

## Problèmes fréquents

- **« GPU : AUCUN »** : mets à jour le driver NVIDIA (NVIDIA App), puis relance `Installer VoxShift.bat`.
- **Message orange « Hz »** : ton micro et le câble ne sont pas à la même fréquence. Mets les deux à 48000 Hz.
- **La voix grésille ou se coupe** : augmente la taille de bloc, désactive « Anti-bruit sortie », ou passe en `fcpe`.
- **Erreur de périphérique au démarrage** : change d'*API audio* (essaie `Windows WASAPI` ou `MME`).
  Le micro et la sortie doivent être réglés sur la même fréquence (48 000 Hz) dans Panneau de configuration → Son.
- **Les raccourcis ne marchent pas en jeu** : clic droit sur l'icône VoxShift → Exécuter en tant qu'administrateur.
- **Un modèle ne se charge pas** : il a sûrement été entraîné avec un autre vocoder que HiFi-GAN, ou c'est un modèle v1 très ancien. Prends-en un autre.

---
Le moteur d'inférence (`infer/`, `tools/`) provient du projet
Retrieval-based-Voice-Conversion-WebUI (licence MIT, voir `LICENSE_RVC.txt`). VoxShift est aussi sous licence MIT (voir `LICENSE`).
