# AI Workspace

Une VM locale Ubuntu 26.04 LTS avec un bureau Xfce en français suisse. Le lanceur natif GTK utilise libvirt, la console SPICE de virt-manager et le terminal Ptyxis. Il n’y a aucun serveur web de gestion à maintenir.

![Fenêtre du lanceur avec la VM en marche](assets/launcher.png)

## Ouvrir la VM

Chercher **AI Workspace** dans les applications Ubuntu. **Mot de passe du bureau** affiche le mot de passe initial de la session `dev`. Choisir **Ouvrir le bureau**, puis le compte **AI Workspace**. Le clavier est suisse romand. L’action **Terminal** ouvre la même session de travail par SSH. Les deux actions démarrent la machine si nécessaire.

Un clic droit sur le lanceur donne directement accès au bureau ou au terminal. La roue dentée ouvre les réglages dans virt-manager. Fermer la console laisse tourner la machine et les tâches en cours. Pour libérer la mémoire, choisir **Arrêter la machine** après avoir enregistré le travail.

| Besoin | Commande sur le poste |
|---|---|
| Panneau de contrôle | `ai-box` |
| Ouvrir le bureau | `ai-box desktop` |
| Mot de passe initial, affichage local uniquement | `ai-box password` |
| Terminal avec démarrage automatique | `ai-box ssh` |
| Session administrateur avec démarrage automatique | `ai-box admin` puis `sudo -i` |
| Accès direct si la VM tourne déjà | `ssh ai` ou `ssh ai-admin` |
| État et capacité du disque | `ai-box status` |
| Arrêt propre | `ai-box stop` |
| Vérifier la machine | `ai-box check` |

Depuis ce dossier, `./ai` peut remplacer `ai-box`. Si le shell ne trouve pas encore le raccourci, utiliser `~/.local/bin/ai-box`. `passwd` dans la session de travail change le mot de passe du bureau. Le lanceur ne conserve que la valeur initiale. L’administrateur peut le réinitialiser avec `sudo passwd dev` dans la VM.

## Travailler

- Le dossier `~/projects` de **dev dans la VM** est réservé aux copies de travail. Cloner les dépôts nécessaires depuis la VM avec des accès limités. Pour importer quelques fichiers depuis le poste, utiliser par exemple `scp document.md ai:projects/`.
- Les commandes `codex`, `claude`, `vibe` et `opencode` sont installées pour dev. Les lancer dans un terminal du bureau ou après `ssh ai`. Chaque fournisseur demandera sa propre connexion. Firefox permet d’utiliser ChatGPT, Claude et Le Chat. Aucun abonnement ni accès Git n’est fourni par le modèle.
- VS Code, Git, gh, Python, uv, Node, npm, pnpm, tmux, Docker rootless, Compose et Playwright sont disponibles. Les navigateurs Playwright sont installés dans le cache de dev. Les projets JS peuvent installer leurs propres dépendances.
- Depuis VS Code sur le poste, utiliser Remote SSH avec `ai`. Pour voir un serveur web lancé dans la VM sur le port 3000, garder `ssh -N -L 127.0.0.1:8080:127.0.0.1:3000 ai` ouvert et visiter http://127.0.0.1:8080.
- Vérifier `df -h /` et `docker system df` dans la VM avant des builds importants. Les images Docker et les caches partagent les 20 Gio. Les instantanés consomment de l’espace sur le poste.

## Périmètre d’isolation

| Élément | Configuration |
|---|---|
| VM | `qemu:///system`, `ai-workspace`, 8 vCPU, 20 Gio de RAM, disque QCOW2 dynamique de 20 Gio |
| Réseau | NAT dédié `virbr-ai`, hôte `192.168.241.1`, VM `192.168.241.2` |
| Filtrage | `clean-traffic`, SSH entrant depuis la passerelle, DNS vers celle-ci, blocage des plages privées et locales définies dans [workspace.py](workspace.py), sorties publiques TCP 22/80/443 et UDP 123 |
| Partages | Aucun dossier hôte, aucun socket Docker de l’hôte, aucun transfert d’agent SSH, presse-papiers et transfert de fichiers SPICE désactivés |
| Accès | `dev` sans sudo, `ops` avec sudo sans mot de passe uniquement dans la VM. SSH par clés dédiées. Connexion SSH directe de root interdite. |

Les agents, les projets et le profil Firefox de **dev** partagent les mêmes droits dans la VM. Utiliser des comptes et des jetons dédiés, et garder les accès production hors de cet environnement. La sortie HTTPS permet d’envoyer des données à des services Internet. Le filtre ne fournit pas de liste blanche de domaines. Les adresses publiques accessibles via un VPN ne sont pas systématiquement bloquées.

Les clés privées et le mot de passe initial en clair sont dans `~/.local/share/ai-workspace/` sur l’hôte, répertoire privé de mode 0700 et fichiers sensibles de mode 0600. Ne pas le partager. La clé de la VM est enregistrée à la première connexion. En cas de changement de clé inattendu, vérifier la machine avant de se reconnecter.

## Modèle reproductible

Le modèle combine l’[image Ubuntu Cloud officielle](https://cloud-images.ubuntu.com/releases/26.04/release/), des définitions libvirt et des scripts de configuration. La création vérifie la signature Canonical du manifeste et le SHA-256 de l’image. L’identifiant cloud-init, les clés et le mot de passe sont générés localement. Aucun disque ni secret n’est versionné.

Sur un **nouvel hôte Ubuntu 26.04 amd64** avec KVM activé et un compte autorisé à accéder à libvirt système, installer les dépendances manquantes puis lancer, en tant qu’utilisateur normal depuis le dépôt, les trois étapes suivantes.

```bash
sudo apt install qemu-kvm libvirt-daemon-system libvirt-clients virt-manager cpu-checker \
  qemu-utils cloud-init genisoimage ubuntu-keyring gpgv openssl curl openssh-client \
  python3-yaml python3-gi libgtk-4-bin gir1.2-gtk-4.0 gir1.2-adw-1 ptyxis desktop-file-utils libxml2-utils
./ai create
./ai setup
./ai install
```

- `create` réserve le nom `ai-workspace` pour le domaine, le pool, le réseau et le filtre. Le stockage se trouve sous `/var/lib/libvirt/images/ai-workspace`. L’image de base est en cache dans `~/.cache/ai-workspace/`. Vérifier que le sous-réseau est libre. La création refuse de remplacer une machine ou un état existant. Après une création partielle, inspecter ces ressources avant de réessayer.
- `setup` installe les paquets et applique les réglages par SSH. Les versions directes des outils sont dans [guest/tools.sh](guest/tools.sh). Les versions Ubuntu, les dépôts éditeurs et les dépendances transitives évoluent. Le script applique le profil Ubuntu de Firefox au chemin exact du binaire Mozilla pour rétablir les espaces de noms du navigateur. Redémarrer la machine après les mises à jour du noyau ou pour appliquer les paramètres du bureau.
- `install` ajoute les raccourcis dans le compte local et un `Include` ciblant les alias dans `~/.ssh/config`. Une copie de la configuration initiale, si elle existait, est conservée dans le répertoire d’état sous `ssh-config.before`. Si le dépôt est déplacé, vérifier le lien `~/.local/bin/ai-box` et réinstaller le lanceur.
- `./update.sh` rejoue la configuration complète, met à jour Ubuntu, réinstalle les versions choisies et lance les tests. L’exécuter hors session de travail. Pour changer de version d’un agent, modifier d’abord le script correspondant. Les outils peuvent aussi avoir leur propre mécanisme de mise à jour.

La VM de test locale possède un instantané à froid **base-ready**, pris avant la connexion des fournisseurs. Il contient l’identité de cette machine. Une restauration écraserait les changements postérieurs. Sauvegarder les projets ailleurs avant toute restauration. Pour construire une autre machine, repartir des scripts avec des noms, un réseau, une adresse MAC et des accès distincts. Le projet gère une instance à la fois.

## Tests

```bash
/usr/bin/python3 -m unittest discover -s tests -v
./tests/ui.sh
./ai check
/usr/bin/python3 tests/live.py
```

Le test GTK utilise `gtk4-broadwayd` sur une socket Unix privée, avec le backend de la VM simulé. `./ai check` démarre la vraie VM et vérifie les programmes, Docker, Firefox et Chromium. Le dernier test attend une VM démarrée, contrôle la configuration active et tente une connexion vers un port temporaire ouvert uniquement sur le pont de la VM. Ces vérifications n’appellent aucune API d’inférence.
