# AI Workspace

**Un bureau Ubuntu local pour travailler avec plusieurs assistants de développement.** Ouvre une fenêtre GNOME, connecte-toi aux services que tu utilises et travaille dans Firefox, VS Code ou un terminal. Le navigateur, les outils et les dépôts restent dans la même machine virtuelle. Le lendemain, tu retrouves tes sessions en démarrant la machine.

L’application **AI Workspace** et la commande **`aibox`** pilotent la même VM KVM. Elles permettent de choisir les agents, de modifier les ressources, d’exposer quelques dossiers et de revenir à un instantané. Aucune interface web de gestion à héberger. Le poste garde ses propres clés SSH, son navigateur et ses répertoires privés.

![Panneau GTK d’AI Workspace, profil de démonstration avec disque de 40 Gio](assets/launcher.png)

## Pourquoi une VM sur un desktop ?

Une journée de développement mélange souvent plusieurs usages. On demande une modification à Claude Code, on en discute dans ChatGPT, on lance les tests avec Codex, puis on vérifie le résultat dans Firefox. Ici, un seul démarrage donne à tous ces outils le même environnement graphique, les mêmes chemins et le même réseau. Une commande lancée par erreur hors du dossier du projet reste dans le système invité, sous réserve des accès qu’on lui a accordés.

Ce choix coûte de la RAM, de l’espace disque et une seconde installation Ubuntu à maintenir. Il convient surtout à un poste Linux de développement. Pour des agents qui doivent être isolés les uns des autres, créer **une VM par contexte de confiance**. Les outils d’une même session `dev` ont les mêmes droits sur les données de cet utilisateur.

| Solution | Quand la choisir | Ce qu’AI Workspace apporte ici |
|---|---|---|
| [Docker Engine](https://docs.docker.com/learn/content/what-is-a-container/) et Dev Containers | Reproduire les dépendances d’un projet ou exécuter une suite de tests. Les conteneurs Linux classiques partagent le noyau du système qui les héberge. | Un noyau invité et un bureau complet pour le navigateur, l’IDE et les CLI. Docker rootless reste disponible **dans** la VM pour les projets. |
| [Docker Sandboxes](https://docs.docker.com/sandboxes/) | Isoler des agents en microVM et contrôler leurs accès aux projets, identifiants et destinations réseau. | Un poste de travail GNOME persistant où l’utilisateur ouvre lui-même ses applications et peut ajouter d’autres outils Linux. |
| [NVIDIA OpenShell](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/runtimes) | Administrer des environnements d’agents via une passerelle avec plusieurs moteurs d’exécution, dont des microVM. | Une application locale qui utilise le service libvirt du poste. Les mises à jour de la VM et des agents sont gérées dans l’invité. |
| [GNOME Boxes](https://apps.gnome.org/Boxes/) ou [virt-manager](https://virt-manager.org/) | Installer et administrer des machines généralistes. | Les modèles, le réseau, les accès SSH, le bureau et les outils sont préparés ensemble. La console et les réglages avancés restent accessibles dans virt-manager. |

## Démarrage rapide

### Sur un poste déjà configuré

1. Cherche **AI Workspace** dans le menu Ubuntu ou lance `aibox`. Le sélecteur du haut change de profil.
2. Choisis **Mot de passe du bureau** pour consulter le mot de passe initial, puis **Ouvrir le bureau**. Le compte est **AI Workspace** (`dev`), le clavier suisse romand. Utilise `passwd` dans l’invité pour changer ce mot de passe. Le lanceur garde uniquement la valeur initiale.
3. Ouvre **Terminal SSH** pour le même espace de travail en ligne de commande. Les deux raccourcis démarrent la VM si nécessaire. Fermer la fenêtre laisse les tâches tourner. Enregistre ton travail puis utilise **Arrêter la machine** pour libérer sa mémoire.

Le nom de l’application reste AI Workspace. `ai-box` est un alias de compatibilité. Depuis le dépôt, `./ai` remplace `aibox` dans toutes les commandes ci-dessous.

### Première installation sur Ubuntu 26.04 amd64

Il faut une virtualisation matérielle activée dans l’UEFI, l’accès à `qemu:///system` et un GPU dont le pilote expose un nœud DRM utilisable par QEMU. Prévoir de la mémoire pour le poste en plus de celle allouée à la VM. Une connexion Internet est nécessaire à l’installation.

**Avec le paquet local** construit depuis le dépôt, exécuter ces commandes en adaptant le chemin si nécessaire.

```bash
sudo apt install ./dist/ai-workspace_1.0.0~rc2_amd64.deb
kvm-ok
virsh -c qemu:///system list --all
ls /dev/dri/renderD*
aibox
```

**Depuis les sources**, installer les dépendances puis les raccourcis utilisateur.

```bash
sudo apt install python3 python3-yaml python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
  ptyxis virt-manager libvirt-clients libvirt-daemon-system qemu-system-x86 \
  qemu-system-modules-opengl qemu-system-modules-spice qemu-utils virtiofsd \
  cpu-checker iproute2 cloud-init-base genisoimage ubuntu-keyring ca-certificates \
  curl gpgv openssl openssh-client desktop-file-utils sensible-utils libxml2-utils acl pciutils
./ai install
./ai
```

Lancer l’application avec son **compte normal**. Si libvirt refuse l’accès, vérifier les autorisations du poste et la politique d’administration locale. L’administration de libvirt système est un privilège important. Avec les sources, garder le dépôt à son emplacement, car les liens dans `~/.local/bin` et l’entrée de menu pointent dessus. Vérifier `command -v aibox` si le paquet et les raccourcis locaux coexistent.

Dans l’application, choisir **Créer la machine** pour le profil par défaut ou **+** pour un modèle différent. La roue dentée donne accès au matériel et au YAML avant création. La première installation télécharge plusieurs Gio. Garder la fenêtre ouverte. Pour suivre chaque étape dans un terminal, utiliser `aibox bootstrap`.

### Choisir son modèle

| Modèle | vCPU | RAM | Disque QCOW2 | Agents initiaux | Maintenance |
|---|---:|---:|---:|---|---|
| [ubuntu-dev](templates/ubuntu-dev.yaml) | 8 | 20 Gio | 40 Gio | Codex, Claude Code, Mistral Vibe, OpenCode | Hebdomadaire |
| [ubuntu-minimal](templates/ubuntu-minimal.yaml) | 4 | 8 Gio | 40 Gio | Codex | Hebdomadaire |
| [ubuntu-secure](templates/ubuntu-secure.yaml) | 8 | 20 Gio | 40 Gio | Aucun | Quotidienne |

Tous les profils ont GNOME, les outils de développement et la même politique réseau initiale. Le modèle `ubuntu-secure` permet de choisir ses agents plus tard. Le disque est alloué progressivement. Les premiers profils de test de 20 Gio restent compatibles, sans extension automatique. Les images Docker, les caches et les instantanés peuvent vite remplir le stockage.

```bash
aibox templates
aibox --profile labo init --template ubuntu-minimal
aibox --profile labo config edit
aibox --profile labo bootstrap
aibox profiles list
aibox profiles use labo
aibox desktop
aibox profiles use ai-workspace
```

L’option `--profile` précède la commande et ne change que cet appel. Le sélecteur GTK et `profiles use` enregistrent le profil actif. Chaque VM a ses propres clés, mot de passe, disque, réseau /24, filtre et adresse MAC. Les noms utilisent des minuscules, des chiffres et des tirets. Le programme refuse de remplacer une machine existante ou des clés locales.

## Travailler et se connecter

| Action | Commande côté poste |
|---|---|
| Panneau de contrôle, console SPICE, réglages libvirt | `aibox`, `aibox desktop`, `aibox settings` |
| Démarrer, lire l’état ou demander l’arrêt | `aibox start`, `aibox status`, `aibox stop` |
| Afficher le mot de passe initial dans un terminal local | `aibox password` |
| Session de travail sans sudo | `aibox ssh` ou `ssh ai` si déjà démarrée |
| Session de maintenance avec sudo dans l’invité | `aibox admin` ou `ssh ai-admin` |
| Autre profil déjà démarré, par exemple `labo` | `ssh ai-labo`, `ssh ai-labo-admin` |
| Tester la 3D, le bureau et les outils | `aibox check` |

- **Projets**. Cloner les dépôts dans `~/projects` dans la VM, avec des accès limités. Pour une copie ponctuelle depuis le poste, utiliser `scp document.md ai:projects/`. VS Code Remote SSH peut utiliser le même alias.
- **Navigateur**. Ouvrir ChatGPT, Claude ou Le Chat dans Firefox **dans la VM**. Les cookies persistent sur le disque invité. C’est aussi l’endroit le plus simple pour valider un OAuth avec retour sur `localhost`. Les comptes, clés d’API et abonnements sont à fournir séparément.
- **Développement web**. Pour une application écoutant sur le port 3000 de la VM, ouvrir `http://127.0.0.1:3000` dans son Firefox. Pour la consulter depuis le poste, garder `ssh -N -L 127.0.0.1:8080:127.0.0.1:3000 ai` ouvert et visiter `http://127.0.0.1:8080`.
- **Ressources**. Le panneau mesure l’activité CPU entre deux relevés, la mémoire résidente de QEMU et l’espace alloué au volume sur le poste. Dans la VM, `df -h /` et `docker system df` indiquent l’espace réellement disponible et le coût des images.

## Retrouver les fichiers d’une VM

Ouvrir **⚙ Configuration → Emplacements** pour voir et copier les chemins du profil. La commande `aibox paths` donne les mêmes informations en JSON. Pour consulter une autre VM sans changer le profil actif, utiliser `aibox --profile labo paths`.

| Donnée | Chemin par défaut sur le poste |
|---|---|
| Profil de chaque machine | `~/.config/ai-workspace/workspaces/<nom>.yaml` |
| Nom du profil actif, après le premier changement | `~/.config/ai-workspace/active` |
| Disque des nouvelles VM avec instantanés internes | `~/AI Workspace/<nom>/system.qcow2` |
| Support de démarrage cloud-init | `~/AI Workspace/<nom>/seed.iso` |
| Clés, mot de passe initial et notes du profil principal | `~/.local/share/ai-workspace/` |
| Accès privés d’un autre profil | `~/.local/share/ai-workspace/profiles/<nom>/` |
| Image Ubuntu téléchargée et cache de détection 3D | `~/.cache/ai-workspace/` |

`~` représente le dossier personnel du compte qui exécute Aibox. `XDG_CONFIG_HOME` et `XDG_CACHE_HOME` peuvent déplacer la configuration et le cache. Les modèles fournis dans le dépôt servent à initialiser les profils. Une mise à jour du paquet laisse les YAML des utilisateurs en place. Les répertoires de volumes sont exclus des choix de partage VirtioFS.

**Compatibilité.** Les VM créées avant la RC2 conservent leurs volumes dans `/var/lib/libvirt/images/<nom>/`. Aibox vérifie le chemin enregistré dans libvirt. Il ne déplace aucun disque existant. Éviter de renommer les répertoires ou de déplacer les fichiers manuellement, car le domaine, le pool et les instantanés contiennent des chemins absolus.

**Accès au stockage personnel.** Le domaine, le pool, les filtres et le réseau restent gérés par `qemu:///system`. Les noms de ressources sont donc partagés à l’échelle du poste. Un répertoire personnel privé peut empêcher [le processus QEMU de traverser les dossiers parents](https://libvirt.org/drvqemu.html). Lors de la création, le panneau annonce le droit requis. En CLI interactive, Aibox demande confirmation si le droit manque sur le dossier personnel. Pour une installation automatisée, `aibox bootstrap --allow-home-traversal` permet de l’accorder explicitement.

La règle ACL `u:libvirt-qemu:--x` est ajoutée si nécessaire sur le dossier personnel, `AI Workspace` et le répertoire de la machine. Elle est persistante et ne se propage pas aux sous-dossiers. Elle autorise la traversée de chemins connus, sans accorder le droit de lister le contenu. Les permissions des fichiers et les règles du système restent applicables. Ce droit concerne le compte de service commun à QEMU sur le poste. Vérifier avec `getfacl "$HOME" "$HOME/AI Workspace"`. Le système de fichiers doit accepter les ACL POSIX. Libvirt peut changer le propriétaire des volumes. Sauvegarder séparément les données de la VM éteinte, son profil et ses accès privés.

## Choisir le GPU

Dans **⚙ Configuration → Accélération graphique**, choisir un mode ou une carte détectée et enregistrer. La fiche de la VM affiche le GPU utilisé quand elle tourne, ou la carte configurée quand elle est arrêtée. La sélection est appliquée à la prochaine mise en marche depuis l’arrêt complet, sans couper une session en cours.

```yaml
graphics:
  acceleration: true
  gpu: auto
```

- `auto` privilégie une carte dédiée puis essaie les autres cartes disponibles en cas d’échec d’initialisation graphique. Le classement tient compte du modèle PCI et de la mémoire vidéo déclarée quand elle est disponible. C’est une estimation, sans mesure comparative des performances.
- `power-save` privilégie le GPU intégré. Les deux modes gardent la 3D obligatoire.
- Un identifiant PCI, par exemple `pci-0000:01:00.0`, impose une carte précise. L’identifiant est résolu à chaque démarrage. Si la carte manque ou si l’initialisation échoue, Aibox affiche l’erreur sans changer de GPU.

```bash
aibox gpu list
aibox gpu set auto
aibox gpu set power-save
aibox gpu set pci-0000:01:00.0   # utiliser un identifiant de la liste locale
aibox status
aibox check
```

Les anciens profils sans section `graphics` utilisent `auto`. La carte choisie est le moteur de rendu du poste, partagé via VirGL. Un démarrage peut échouer avec libvirt même si OpenGL fonctionne directement sur le poste. Les échecs d’initialisation graphique des modes automatiques sont mémorisés pour ce compte jusqu’au redémarrage de l’hôte. `aibox gpu retry` permet de réessayer au prochain démarrage de la VM après une correction. Le mode forcé ignore le cache. Aibox ne modifie aucune règle globale AppArmor ni les autorisations des périphériques NVIDIA.

Sur le poste de validation, le pilote NVIDIA 620.73.04 de la RTX 5070 Ti a renvoyé `EGL_NOT_INITIALIZED` sous libvirt. Le repli sur la Radeon intégrée a permis de démarrer GNOME et de tester le rendu matériel. Une erreur de disque, de réseau ou un échec après démarrage du système invité ne déclenchent pas un deuxième démarrage.

## Modifier la configuration

Le fichier du profil principal est **`~/.config/ai-workspace/workspaces/ai-workspace.yaml`**. Le répertoire respecte `XDG_CONFIG_HOME`. La roue dentée propose un formulaire et **Éditer le YAML**. La CLI utilise `VISUAL`, puis `EDITOR`, puis `sensible-editor`. L’enregistrement valide les champs et remplace le fichier de façon atomique. Garder les secrets hors du YAML. Les changements de formatage et les commentaires ne sont pas préservés.

Le YAML décrit ce que tu souhaites. **Libvirt conserve la définition XML effective**. Le programme lit cette définition, affiche les écarts et ne modifie que les champs gérés. `virsh -c qemu:///system dumpxml ai-workspace --inactive` donne le XML persistant. En cas de modification dans virt-manager, **Lire la VM** permet de reprendre les ressources du domaine dans le formulaire. L’adresse et la MAC sont fixes après création.

```bash
aibox config path
aibox config show
aibox config edit
aibox config validate
aibox config diff
aibox stop
aibox status          # attendre l’état « shut off »
aibox config apply
aibox start
```

Les vCPU, la mémoire, le disque, les échanges SPICE et les partages se modifient machine éteinte. **L’extension du disque est définitive.** Au prochain démarrage par Aibox, le programme termine l’extension de la partition racine ext4 et applique les montages par SSH. En cas d’échec, il conserve les étapes en attente pour une nouvelle tentative. Les agents et le calendrier se synchronisent séparément.

### Partager un dossier précis

Utiliser **Dossiers partagés** et conserver la lecture seule pour commencer. Voici un extrait de profil pour un répertoire existant appartenant à l’utilisateur du poste.

```yaml
shared_folders:
  - source: ~/Projets/documentation
    target: /mnt/docs
    readonly: true
```

Le partage [VirtioFS](https://libvirt.org/kbase/virtiofs.html) est visible sous `/mnt/docs` dans la VM. Les sources doivent être des sous-répertoires non masqués du dossier personnel, sans lien symbolique ni chevauchement. Vérifier leur contenu, y compris les fichiers cachés imbriqués comme `.env`. En mode passthrough, les permissions reposent sur les identifiants numériques des utilisateurs. Vérifier `id -u` des deux côtés si nécessaire. `aibox shares sync` réapplique les montages correspondant aux périphériques déjà actifs.

Un agent peut lire et transmettre les données exposées. En écriture, il peut aussi modifier ou supprimer les fichiers sur le poste. Éviter d’exposer le dépôt du lanceur, des clés, un dossier contenant des scripts exécutés sur l’hôte ou des données de production. Un instantané de la VM ne restaure **jamais** les dossiers partagés.

## Ce qui est installé

Le point de départ est l’[image Ubuntu Cloud 26.04 LTS amd64](https://cloud-images.ubuntu.com/releases/26.04/release/). [Le téléchargement](scripts/image.sh) vérifie avec le trousseau Ubuntu la signature du manifeste, puis l’empreinte SHA-256 de l’image. [Cloud-init](provision.py) initialise les identités, le mot de passe local, le réseau et le disque. L’interface graphique est la session Ubuntu GNOME de `ubuntu-desktop-minimal`, avec les applications sélectionnées dans [desktop.sh](guest/desktop.sh). La configuration reste plus légère que l’installation étendue de l’ISO Desktop.

| Composant | Contenu et origine |
|---|---|
| Bureau | GDM, GNOME Shell sur Wayland, thème Yaru, Nautilus, Ptyxis, éditeur GNOME, outils PDF et images, trousseau, XWayland, Mesa, agent SPICE. Locale `fr_CH.UTF-8`, clavier `ch+fr`, fuseau Europe/Zurich. |
| Développement | Git, GitHub CLI, SSH, tmux, ripgrep, jq, compilateurs, Python, pip, venv, Node.js et npm via [les paquets Ubuntu](guest/system.sh). |
| Applications | [Firefox de Mozilla, VS Code de Microsoft et Docker](guest/apps.sh) via leurs dépôts APT, avec vérification des empreintes des clés. Docker rootless, Buildx et Compose. Le service Docker système est désactivé. |
| Outils utilisateur | [uv, pnpm, Playwright et Chromium](guest/tools.sh) pour `dev`. Les versions directes d’uv, pnpm et Playwright sont fixées dans le script. |
| Agents au choix | [Codex](https://www.npmjs.com/package/@openai/codex) via `@openai/codex`, [Claude Code](https://www.npmjs.com/package/@anthropic-ai/claude-code) via `@anthropic-ai/claude-code`, [Mistral Vibe](https://pypi.org/project/mistral-vibe/) via `uv tool install mistral-vibe` et [OpenCode](https://www.npmjs.com/package/@opencode/cli) via `@opencode/cli`. Commandes `codex`, `claude`, `vibe` et `opencode` sous `~/.local/bin` dans la VM. |

**Versions observées sur la machine de validation le 28 décembre 2026**, susceptibles d’évoluer avec les dépôts.

- Poste Ubuntu 26.04.1, QEMU 10.2.1, libvirt 12.0.0, virt-manager 5.1.0, virglrenderer 1.2.0, virtiofsd 1.13.2, GTK 4.22.4, libadwaita 1.9.1, PyGObject 3.56.2 et PyYAML 6.0.3. La liste de dépendances du paquet est dans [packaging/control](packaging/control).
- Invité GNOME Shell 50.1, Firefox 162.0.2, VS Code 1.151.1, Git 2.53.0, gh 2.46.0, Python 3.14.4, uv 0.14.0, Node 22.22.1, npm 9.2.0, pnpm 12.31.0, tmux 3.6, Docker 29.10.2, Compose 5.8.1 et Playwright 1.66.1.
- Codex 0.180.0, Claude Code 2.1.358, Mistral Vibe 3.2.9 et OpenCode 2.6.7. L’inventaire courant se lit avec `aibox agents list`.

### Post-installation et mises à jour

Le programme [déploie](remote.py) les scripts dans `/usr/local/lib/aibox` sur l’invité. Les scripts système s’exécutent via `ops`. Les téléchargements et installations npm et uv des agents s’exécutent sous `dev`. [Le script de post-installation](guest/post-install.sh) écrit la sélection dans `/etc/aibox-agents` et configure le minuteur systemd. [La liste des agents et des registres](guest/agents.sh) est définie dans le code. Le YAML ne contient aucune commande à exécuter.

| Commande | Effet |
|---|---|
| `aibox agents list --json` | Interroge les versions de la VM déjà démarrée et indique la sélection du profil. |
| `aibox agents sync` | Installe les agents absents, actualise les raccourcis et applique le calendrier. Décocher un agent conserve son exécutable, ses sessions et ses données. |
| `aibox agents update` | Compare les versions sélectionnées à celles de npm ou PyPI et installe les versions différentes. |
| `aibox agents update vibe` | Met à jour le seul agent sélectionné pour cet appel. |
| `aibox setup` | Rejoue l’installation complète, met à niveau Ubuntu, applique les réglages et exécute les contrôles. À faire hors session de travail. |
| `aibox bootstrap` | Crée la VM si nécessaire, lance `setup`, puis installe les alias et les raccourcis. Une installation interrompue après définition de la VM peut être relancée ainsi. |

Dans **Agents et mises à jour**, choisir une fréquence et **Synchroniser**. Le profil accepte `updates.enabled` et `updates.channel` (`daily` ou `weekly`). La tâche exécute les mises à niveau APT puis actualise les agents gérés. Elle utilise un délai aléatoire de 30 minutes au maximum et rattrape les échéances manquées au démarrage suivant. Elle ne démarre pas une VM éteinte. Les mises à jour de sécurité Ubuntu restent indépendantes. Aucun redémarrage automatique n’est demandé.

Pour consulter la prochaine exécution et le journal, utiliser `systemctl list-timers aibox-update.timer` et `sudo journalctl -u aibox-update.service` via `aibox admin`. Après une mise à jour du noyau, vérifier `/var/run/reboot-required` et choisir un moment pour redémarrer. Le minuteur ne met pas à jour l’application du poste, les dépendances d’un projet ou les outils épinglés par `tools.sh`. Chaque éditeur peut également proposer son propre mécanisme de mise à jour.

## Frontières de la VM et limites

- **3D obligatoire.** [VirtIO-GPU avec VirGL](https://www.qemu.org/docs/master/system/devices/virtio/virtio-gpu.html) utilise un nœud de rendu DRM du poste. [La console SPICE](https://libvirt.org/formatdomain.html#graphics-devices) est locale, sans port public. `aibox check` dessine dans un framebuffer EGL/GLES, relit la couleur et rejette les moteurs logiciels connus. Le bureau a été testé avec Radeon et Mesa. Aucun passage direct de carte PCI, CUDA ou accès dédié à la VRAM n’est configuré. Le rendu 3D sollicite les pilotes du poste.
- **Réseau.** NAT dédié par profil. Pour le premier profil, le pont `virbr-ai` utilise `192.168.241.1` et la VM `192.168.241.2`. [Le filtre libvirt](workspace.py) autorise SSH depuis cette passerelle, DNS vers elle et les sorties publiques TCP 22/80/443 et UDP 123. Il bloque notamment les plages privées et locales spécifiées. Une connexion HTTPS peut transmettre des données. Les adresses publiques accessibles via un VPN ne sont pas systématiquement bloquées. Il n’y a pas de filtrage par domaine.
- **Données.** Aucun montage hôte, transfert d’agent SSH, presse-papiers partagé, transfert de fichiers SPICE ou socket Docker du poste par défaut. Un profil Firefox connecté et les secrets de `dev` restent lisibles par des processus de ce compte. Utiliser des identités distinctes et limiter les autorisations des services distants.
- **Accès.** Les deux clés SSH et le mot de passe initial en clair résident dans `~/.local/share/ai-workspace/`, puis `profiles/<nom>/` pour les autres machines. Répertoire privé de mode 0700 et identifiants de mode 0600. Ne jamais le partager. `ops` dispose de sudo sans mot de passe dans la VM. La clé serveur est mémorisée à la première connexion. Vérifier tout changement inattendu. L’installation ajoute un `Include` dans `~/.ssh/config` et sauvegarde le contenu antérieur s’il existe dans `ssh-config.before`.
- **Persistance.** La commande `aibox paths` identifie le disque et le support cloud-init, y compris pour les anciens profils. Le disque et ses instantanés peuvent contenir des identifiants. Prévoir le chiffrement du poste et des sauvegardes séparées. Retirer le paquet laisse les VM et les profils en place.

## Instantanés et dépannage

Créer les instantanés après arrêt complet. Ils conservent le disque et la définition de la machine. Le YAML de l’hôte et les dossiers VirtioFS restent indépendants. **Restaurer efface les changements ultérieurs dans la VM.** Sauvegarder le travail ailleurs auparavant. Le programme exige une confirmation et refuse une restauration si les partages diffèrent.

```bash
aibox snapshot list
aibox snapshot create avant-mise-a-jour
aibox snapshot note avant-mise-a-jour "Bureau vérifié avant mise à niveau"
# Après sauvegarde, uniquement si une restauration est voulue
aibox snapshot restore avant-mise-a-jour --yes
aibox config diff
```

- **SSH indisponible après changement de bureau**. [network.sh](guest/network.sh) conserve l’IP statique cloud-init avec le moteur Netplan `networkd`. Vérifier la console, l’adresse, le filtre et le service SSH. La migration de l’ancien prototype laisse les paquets Xfce installés et désactive LightDM au profit de GDM.
- **Création partielle**. `aibox create` prépare uniquement la machine de base. `aibox setup` installe les composants invités et `aibox install` prépare les raccourcis locaux. Si la création s’est arrêtée avant la définition du domaine, inspecter les clés, le pool, le filtre et le réseau du même nom avant de réessayer. Les collisions sont refusées.
- **Échec graphique**. Vérifier les permissions de QEMU sur `/dev/dri/renderD*`, les modules OpenGL et SPICE et le résultat de `aibox check`. Un nœud DRM présent à lui seul ne garantit pas que le pilote est compatible VirGL.

## Tester et construire le paquet

```bash
sudo apt install libgtk-4-bin jq dpkg
/usr/bin/python3 -m unittest discover -s tests -v
./tests/ui.sh
./scripts/build-deb.sh
apt-get -s --no-remove install ./dist/ai-workspace_1.0.0~rc2_amd64.deb
```

Le test GTK fonctionne sur un affichage Broadway privé avec une VM simulée. `AI_UI_CAPTURE=assets/launcher.png ./tests/ui.sh` reproduit la capture du panneau. [La CI](.github/workflows/ci.yml) exécute les tests hors VM et vérifie le paquet. Le paquet contient l’application et les scripts, les modèles et le lanceur. L’installation ne crée aucune VM.

Sur un poste de test équipé de KVM, `aibox check` utilise une vraie VM. `/usr/bin/python3 tests/live.py` attend le profil principal démarré sans partage avec la configuration d’origine. Il vérifie les deux identités SSH et tente une connexion vers un port témoin du pont pour contrôler le filtrage. Aucun test n’utilise de compte fournisseur ou d’API d’inférence.

## Feuille de route

| Étape | État de la version 1.0.0~rc2 |
|---|---|
| 0.2 · Bureau et configuration | Ubuntu GNOME Wayland, 3D obligatoire, YAML validé et lecture des ressources libvirt. |
| 0.3 · Application | Éditeur YAML, réglages du matériel et de SPICE, dossiers VirtioFS avec lecture seule par défaut. |
| 0.4 · Maintenance | Installation des quatre agents, inventaire, mise à jour individuelle ou programmée, tests du navigateur et du GPU. |
| 0.5 · Profils | Modèles, identités et réseaux séparés, création et restauration d’instantanés à froid. |
| 1.0 · Distribution | Assistant de premier démarrage, commandes unifiées, documentation, tests GTK et paquet Debian local. |

Avant publication, choisir la licence du projet, valider la CI sur le dépôt distant et élargir les essais aux postes Intel et NVIDIA sans GPU AMD. Le paquet installe les scripts qui récupèrent les outils auprès de leurs éditeurs. Chaque outil conserve ses propres conditions d’utilisation.
