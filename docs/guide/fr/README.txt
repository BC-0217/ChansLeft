ChansLeft · v0.3.0
https://github.com/BC-0217/ChansLeft/releases/tag/v0.3.0

ChansLeft est un assistant local permettant d'inspecter des fichiers, de comparer des versions de compilation et de vérifier les versions publiées. Il communique avec votre client IA via les entrées et sorties standard. Il ne nécessite ni compte ni service hébergé.

Installation sous Windows

Téléchargez le fichier ZIP pour Windows depuis la page de publication et décompressez-le. L'exécutable n'est pas signé. Comparez le hachage SHA-256 du fichier ZIP téléchargé avec la valeur indiquée sur la page de publication. Choisissez un dossier dédié ne contenant que des fichiers auxquels vous faites confiance et que vous êtes prêt à partager avec votre client IA. Ne sélectionnez pas un lecteur, votre dossier personnel ou un dossier contenant des informations confidentielles.

Se connecter à Codex

Remplacez les deux chemins d’accès d’exemple par des chemins absolus sur votre ordinateur. Si la version précédente est enregistrée sous l’ancien nom, supprimez d’abord cet enregistrement. Exécutez la commande d’enregistrement dans PowerShell, puis démarrez une nouvelle session. Un double-clic sur le fichier exécutable n’ouvre pas d’interface utilisateur graphique.

  # v0.1.x / v0.2.x → v0.3.0
  codex mcp remove chanleft

  # v0.3.0
  codex mcp add chansleft -- C:\Tools\ChansLeft\ChansLeft.exe --root D:\Checks
  codex mcp get chansleft

Premières vérifications

Demandez à votre assistant de comparer deux dossiers de build, de rechercher des fichiers en double ou de résumer un journal. Tous les chemins d’accès aux fichiers dans les requêtes doivent être relatifs au dossier que vous avez sélectionné. Utilisez des barres obliques. La commande suivante vérifie l’utilisation du disque sans client IA.

  C:\Tools\ChansLeft\ChansLeft.exe --root D:\Checks --call disk.usage

Comprendre les résultats

Une analyse incomplète ne constitue pas une vérification réussie. Vérifiez la liste des erreurs et les éventuelles limites atteintes. Une analyse terminée peut tout de même signaler des différences. Un contenu identique ne signifie pas qu’un fichier peut être supprimé en toute sécurité. Le rapport de nettoyage ne fait que suggérer des candidats.

  complete / errors / limit_hit / truncated

Fonctionnalités optionnelles

La comparaison de fichiers, les données structurées, l’analyse du disque, l’inspection d’images, l’analyse des journaux, les outils ZIP, les vérifications de build et les rapports serveur sont disponibles dans un seul programme. L’exécution de builds, l’envoi de requêtes réseau, la collecte de métriques d’hôte, le décodage de vidéos et le stockage d’un cache persistant nécessitent une configuration supplémentaire. N’activez que les profils de build de confiance. Un build peut modifier des fichiers avec vos autorisations.

  capabilities → discover → describe → execute
  batch / job / result

Désinstallation

Supprimez l’enregistrement à l’aide de la dernière commande ci-dessous. Cela ne supprime pas vos fichiers. Pour effectuer une mise à jour, fermez le client, remplacez le programme extrait par la nouvelle version et redémarrez le client.

  codex mcp remove chansleft
