# Configuration

Les réglages lisent `.env` à la racine du projet, puis `/etc/mousetube/mousetube.env` s'il n'y a pas de `.env`.
Copiez l'exemple et remplissez-le (`cp .env.example .env`) : voir aussi le [README](https://github.com/mouseTube/mousetube_API#2-create-a-env-file).

## Variables d'environnement

| Variable | Obligatoire | Défaut | Notes |
|---|---|---|---|
| `DEBUG` | non | `false` | `true` seulement pour le développement local. |
| `SECRET_KEY` | **oui quand `DEBUG` est faux** | aucun | L'application refuse de démarrer sans elle. Générez-en une avec `python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"`. |
| `ALLOWED_HOSTS` | oui en production | `localhost,127.0.0.1` | Séparés par des virgules. `web` (le nom du service dans le réseau Docker) est toujours ajouté : le serveur du frontend interroge l'API à cette adresse. |
| `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS` | oui en production | localhost:3000 et mousetube.local | Origines du site, séparées par des virgules. |
| `FRONT_DOMAIN` | oui en production | `localhost:3000` | Utilisé dans les liens des e-mails et la redirection ORCID. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | oui | hôte `127.0.0.1`, port `3306` | `DB_ROOT_PASS` est aussi lu par l'entrypoint Docker. |
| `DB_SSL`, `DB_SSL_CA`, `DB_SSL_CERT`, `DB_SSL_KEY` | non | `False` | |
| `CELERY_BROKER_URL` | oui | `redis://127.0.0.1:6379/0` | Redis, voir l'étape 4. |
| `CACHE_URL` | non | même serveur Redis, base `1` | Cache partagé utilisé par les limites de débit. |
| `DRF_NUM_PROXIES` | **oui derrière des proxys** | `0` | Nombre de proxys inverses devant Django (HAProxy + nginx = `2`). Avec `0`, chaque visiteur partage l'IP du proxy, donc la limite de connexion (10/min) s'applique à tout le site (le conteneur avertit au démarrage quand c'est `0` hors debug). Vérifiez que votre proxy renseigne `X-Forwarded-For`. |
| `ADMIN_TWO_FACTOR_REQUIRED` | non | vide (= obligatoire) | La double authentification est obligatoire pour les administrateurs (comptes staff). Seul un `false` explicite (ou `0`, `no`, `off`) la rend facultative pour eux : ils se connectent alors avec le mot de passe seul, comme un utilisateur, sauf s'ils l'ont activée (le code est alors toujours demandé). Vide ou absent la garde obligatoire, donc une faute de frappe dans la valeur n'abaisse jamais la protection. |
| `SECURE_HSTS_SECONDS` | non | `31536000` | Appliqué seulement quand `DEBUG` est faux. |
| `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `FRONT_SCHEME` | non | `true` (redirection : `true` sauf `DEBUG`), `true`, `true`, `https` sauf `DEBUG` | Seulement pour un site servi en **http** sur un réseau interne, où aucun proxy n'ajoute le https : mettre les trois premières à `false` et `FRONT_SCHEME=http`. Sans cela, l'API redirige toute requête vers https, le navigateur refuse les cookies de session et CSRF (l'administration et la connexion ORCID ne marchent donc pas) et les liens des e-mails commencent par `https`. Les cookies sont alors `SameSite=Lax`, ce qui suffit quand le site et l'API sont derrière la même adresse. Jamais en production. |
| `USE_X_FORWARDED_HOST` | non | `false` | |
| `ZENODO_API`, `ZENODO_TOKEN` | pour publier | URL du bac à sable, vide | Le jeton est envoyé dans un en-tête Bearer, jamais dans une URL. |
| `CLIENT_ID`, `CLIENT_SECRET` | pour la connexion ORCID | vide | Application OAuth ORCID. |
| `REQUIRE_INSTITUTIONAL_EMAIL` | non | `true` | L'inscription est refusée pour les adresses personnelles (Gmail, Outlook...), voir `mousetube_api/utils/email_domains.py`. Mettez `false` en développement local si vous n'avez qu'une adresse personnelle. |
| `MAX_UPLOAD_SIZE` | non | `5368709120` (5 Gio) | Plafond d'un fichier envoyé, en octets. Gardez `client_max_body_size` de nginx au moins aussi grand. |
| `UPLOAD_FREE_SPACE_RESERVE` | non | `1073741824` (1 Gio) | Espace disque libre qu'un envoi laisse toujours. Ce qu'un fichier peut peser à un moment donné est le plus petit de `MAX_UPLOAD_SIZE` et de ce que le disque contient (divisé par deux quand la copie temporaire et `media/` partagent un disque, moins les envois en cours et cette réserve) : `GET /api/file/upload-limit/` le donne, et le formulaire de fichier le vérifie avant d'envoyer. |
| `DATASET_ZIP_MAX_FILES`, `DATASET_ZIP_MAX_BYTES`, `DATASET_ZIP_PARALLEL` | non | `500`, `21474836480` (20 Gio), `2` | Le zip d'un dataset (utilisateurs connectés seulement) existe en deux sortes, au choix de l'utilisateur : les sons seulement, ou tous les fichiers des enregistrements Zenodo des sons (les tableaux et les images qui les accompagnent aussi), un dossier par enregistrement. Il est envoyé pendant qu'on le fabrique : rien n'est écrit sur le serveur, donc pas d'espace disque à compter ni de reste à nettoyer. Ces réglages limitent les fichiers et les octets d'un zip (vérifiés avant de commencer) et le nombre de zips fabriqués en même temps par tout le serveur (un par utilisateur). |
| `ORCID_BASE_DOMAIN` | non | `orcid.org` | Utilisez `sandbox.orcid.org` avec une application du bac à sable. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USER`, `EMAIL_PASSWORD`, `EMAIL_USE_TLS` | **oui en production** | pas de `EMAIL_HOST` = les e-mails s'impriment dans les logs et, sans `DEBUG`, **les inscriptions sont fermées** | Serveur SMTP. Nécessaire pour les e-mails de confirmation ci-dessous. |
| `DEFAULT_ADMIN_EMAIL`, `DEFAULT_FROM_EMAIL` | oui en production | `mousetube@igbmc.fr`, `no-reply@mousetube.com` | L'adresse de l'administrateur reçoit les demandes de compte. |
| `ADMIN_BASE_URL` | non | `http://localhost:8000` en debug, sinon `https://FRONT_DOMAIN` | Base du lien vers l'admin écrit dans l'e-mail à l'administrateur. |
| `DJOSER_SEND_ACTIVATION_EMAIL` | non | `true` | Gardez-le activé : il envoie le lien de confirmation aux nouveaux utilisateurs. |

## Variables propres à Docker

`RESET_DB=true` recrée la base. Il est refusé sauf si `DEBUG=true` (un `DEBUG` non défini compte comme faux). Les migrations sont versionnées (`mousetube_api/migrations/`) et appliquées au démarrage du conteneur (`migrate`) ; les conversions de lignes existantes qu'un changement de structure demande sont faites par `python manage.py normalize_data`, que le conteneur lance après `migrate` (sans risque à relancer).

## Journal d'audit

Les connexions et les écritures de fichiers sont journalisées, une ligne par événement, dans `logs/audit-AAAA-MM.log`, un fichier par mois (le dossier `logs/` du projet, à côté du code, donc sur l'hôte avec le volume Docker habituel) et sur la console des conteneurs (`docker compose logs web celery`). L'application supprime elle-même les fichiers de plus de 12 mois (`months` du handler `audit_file` dans `settings.py`, à changer si votre politique de sécurité le demande) : il n'y a rien à configurer sur le serveur.

```text
[2026-12-11 18:27:43,885] INFO audit event="login_failed" ip="203.0.113.7" path="/auth/jwt/create/" username="alice" reason="bad_credentials"
[2026-12-11 18:27:44,102] INFO audit event="login" ip="203.0.113.7" path="/auth/jwt/create/" user="alice" user_id=12
[2026-12-11 18:30:02,411] INFO audit event="file_upload" ip="203.0.113.7" path="/api/file/upload_async/" user="alice" user_id=12 name="a.wav" size=1048576 stored="3f2c…_a.wav"
```

| `event` | Quand |
|---|---|
| `login` | Une connexion : mot de passe (et code), ORCID, ou l'admin Django. |
| `login_failed` | Un mauvais mot de passe (`reason="bad_credentials"`) ou un mauvais code de l'application d'authentification (`bad_code`). Le mot de passe n'est jamais écrit. |
| `file_upload` | Un fichier reçu par le serveur (`/media/temp`). |
| `file_create` | Un fichier rattaché à une session d'enregistrement. |
| `file_delete` | Une demande de suppression de fichier. |
| `usv_result_upload` | Un tableau de détections USV envoyé pour un fichier. |
| `news_image` | L'image d'une news posée ou retirée. |
| `logout`, `logout_all` | Une déconnexion de l'admin Django ; « se déconnecter partout » du site (une déconnexion simple du site efface seulement les jetons dans le navigateur, le serveur n'est pas appelé). |
| `admin_edit` | Ce qu'un administrateur ajoute, modifie ou supprime dans l'admin Django : modèle, objet et message de modification (`action` vaut `add`, `change` ou `delete`). |
| `account_activated`, `account_rejected`, `two_factor_reset` | Les décisions sur les comptes, dans l'admin et dans la page de relecture (`target` est le compte). |

`ip` est l'adresse du client telle que la limite de connexion la lit : elle n'est juste que si `DRF_NUM_PROXIES` l'est. Les valeurs sont entre guillemets JSON : un nom de fichier ne peut pas ajouter une ligne. Le renouvellement d'un jeton (`/auth/jwt/refresh/`) et le nettoyage des vieux fichiers temporaires ne sont pas journalisés. Les décisions sur les enregistrements, protocoles et autres entrées de la page de relecture ne le sont pas non plus (seules celles sur les comptes le sont).
