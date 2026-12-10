# Décisions d'architecture (ADR)

Format Michael Nygard : Contexte · Décision · Alternatives · Conséquences. Une décision = un fichier numéroté.
Statuts : Proposée → Acceptée → (Remplacée par ADR-xxxx).

| N° | Titre | Statut |
|---|---|---|
| 0001 | Django 5.2 LTS + PostgreSQL au lieu de Laravel + MySQL | Proposée |
| 0002 | Huey pour les tâches de fond | Proposée |
| 0003 | 302 pour `/c/<code>`, 301 pour les anciens slugs | Proposée |
| 0004 | Téléphone E.164 = identité unique | Proposée |
| 0005 | Code d'activation secret par carte | Proposée |
| 0006 | Multi-pays dès le modèle de données | Proposée |
| 0007 | kliz pour les notifications d'indexation | Acceptée |
| 0008 | Développement dans Docker sous WSL2 Ubuntu | Acceptée |
| 0009 | OTP par WhatsApp Cloud API, SMS Firebase ou passerelle | Acceptée |
| 0010 | Double authentification (TOTP) obligatoire pour l'équipe | Acceptée |
| 0011 | Sauvegardes de la base et des médias hors Docker (dossier de l'hôte, chiffrement, hors site, test de restauration) | Acceptée |
| 0012 | Constructeur de page par blocs encadrés (`apps/blocks`) | Acceptée |
| 0013 | Modèles déclaratifs (`modulis-theme/v1`), options de style et directions artistiques (`canvas` / `swiss`) | Acceptée |

Elles passent à « Acceptée » quand vous validez le plan.
