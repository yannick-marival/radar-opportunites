# Règles pour Claude Code

- Ne jamais supprimer, déplacer, renommer ou écraser un fichier ou un dossier sans mon accord explicite dans la session en cours.
- Tout nettoyage passe par `git rm` dans un commit dédié. Jamais de `rm`, `git clean`, `git restore .`, `git checkout -- .` ni `git add -A` sans accord.
- Ne jamais toucher à `.env`, ni afficher une clé ou un secret dans la conversation.
- Les tests n'écrivent jamais dans le vrai `leads.db` : base temporaire uniquement.
- Rapporter un résultat de tests avec les chiffres exacts de la dernière exécution, jamais de mémoire.
- Une seule session Claude Code à la fois sur ce dossier.
