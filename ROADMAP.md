# CatchUp – Feuille de route de développement

> Planificateur académique avec IA : planification quotidienne + plans de rattrapage après un imprévu.
> Rendu final : **14 décembre 2026** · Objectif de fin : **11 décembre 2026**

---

## Décisions de conception

| Sujet | Choix |
|---|---|
| Plans de rattrapage | 2 à 3 variantes proposées, l'étudiant choisit |
| Modèle IA | Gratuit, via une couche d'adaptation (Ollama / Groq / Gemini, choix à l'étape 4) |
| Disponibilités | Déduites de l'emploi du temps hebdomadaire |
| Découpage | Une tâche = un créneau (les grosses tâches sont découpées par l'étudiant) |
| Modification du plan | Accepter/refuser chaque élément, verrouiller/déplacer un bloc, relancer le moteur |
| Difficulté par matière | Hors v1 |
| Durée manquante | Estimation de l'agent marquée « hypothèse », confirmée par l'étudiant |
| Langue de l'interface | Anglais |
| Authentification | Mot de passe (haché avec bcrypt) |
| Stack | Streamlit · Python · SQLite · LLM gratuit · pytest · exécution locale |

---

## Phases

### Phase 0 – Mise en place
- [x] Dépôt git + `.gitignore` (exclure `.env` et la base SQLite)
- [x] Environnement virtuel Python + `requirements.txt` (streamlit, pytest, bcrypt…)
- [x] Arborescence : `app/` (UI), `core/` (modèles, BD), `engine/` (planification), `agent/` (IA), `tests/`, `data/`
- [x] Fichier `.env.example` pour la configuration du LLM

**Livrable :** projet vide qui démarre (`streamlit run`) et `pytest` qui passe.

### Phase 1 – Modèle de données et SQLite (M1)
- [x] Entités : User, Course, ClassSession (EDT hebdo), Task, StudyWindow (heures d'étude), FixedCommitment (job, examens…), Disruption, RecoveryAction, Plan, PlannedBlock
- [x] Attributs des tâches : titre, type, deadline, durée, priorité, dépendances, statut, flag « hypothèse »
- [x] Couche d'accès à la BD (création / lecture / mise à jour / suppression)
- [x] Règles de priorité de base par type de tâche (examen, devoir noté, exercice optionnel…)
- [x] Script de données synthétiques : 1 étudiant, 5–10 cours, 20–50 tâches, plusieurs semaines

**Livrable :** base de données remplie + tests unitaires du modèle.

### Phase 2 – Planificateur de base, interface (M2) · FR1, FR8
- [ ] Page de connexion / création de compte (mot de passe)
- [ ] Gestion des cours et de l'emploi du temps hebdomadaire
- [ ] Gestion des engagements fixes (job, trajets…)
- [ ] Gestion des tâches (création, modification, suppression, dépendances)
- [ ] Vue d'ensemble : engagements à venir, tâches en attente, actions de rattrapage

**Livrable :** application Streamlit utilisable sans IA.

### Phase 3 – Moteur de planification (M4) · FR5
- [ ] Calcul des créneaux libres à partir de l'EDT hebdo et des engagements fixes
- [ ] Score de priorité : type, urgence de la deadline, durée, dépendances
- [ ] Placement « une tâche = un créneau » en respectant deadlines et dépendances
- [ ] Détection et explication des conflits (aucun créneau assez long, deadline impossible…)
- [ ] Génération de 2–3 variantes (ex. « deadlines d'abord », « charge étalée », « rattrapage intensif »)
- [ ] Respect des blocs verrouillés par l'étudiant
- [ ] Tests pytest complets (contraintes, dépendances, conflits)

**Livrable :** moteur testé, utilisable seul.

### Phase 4 – Agent IA (M3) · FR2, FR3
- [ ] Couche d'adaptation LLM + choix du fournisseur gratuit
- [ ] Saisie de l'imprévu en langage naturel
- [ ] Boucle de questions de clarification quand une information essentielle manque
- [ ] Analyse d'impact en sortie structurée (JSON) : tâches touchées, deadlines à risque, actions de rattrapage
- [ ] Distinction « confirmé » / « hypothèse », aucune deadline inventée, aucun contact automatique de tiers
- [ ] N'envoyer au LLM que les données nécessaires

**Livrable :** agent qui transforme un imprévu en liste structurée de tâches et d'actions.

### Phase 5 – Flux de rattrapage complet · FR4, FR6
- [ ] Enchaînement agent → moteur → 2–3 propositions expliquées
- [ ] Choix d'une variante par l'étudiant
- [ ] Modification : accepter/refuser, verrouiller/déplacer, relancer le moteur
- [ ] Application du plan validé au planning
- [ ] Checklist de rattrapage (tâches + actions comme « contacter le prof », « récupérer les notes »)

**Livrable :** scénario de rattrapage de bout en bout dans l'interface.

### Phase 6 – Suivi et adaptation · FR7
- [ ] Marquer une tâche comme faite / non faite
- [ ] Modifier ses disponibilités
- [ ] Replanification à la demande

**Livrable :** le plan s'adapte à l'avancement réel.

### Phase 7 – Évaluation (M5)
- [ ] Scénarios : cours manqué, devoir en retard, disponibilités réduites
- [ ] Critères : couverture des actions, faisabilité des plans, adaptabilité, fiabilité de l'information
- [ ] Consignation des résultats (actions manquées, conflits, interventions de l'étudiant nécessaires)

**Livrable :** prototype intégré + résultats de test.

---

## Calendrier

| Date | Phase | Objectif du jour |
|---|---|---|
| Lun. 1 déc. | 0 + 1 | Mise en place, modèle de données, BD, données synthétiques |
| Mar. 2 déc. | 2 | Authentification, gestion des cours et de l'EDT hebdo |
| Mer. 3 déc. | 2 | Tâches, engagements fixes, vue d'ensemble |
| Jeu. 4 déc. | 3 | Créneaux libres, score de priorité, placement |
| Ven. 5 déc. | 3 | Conflits, 2–3 variantes, blocs verrouillés, tests |
| Sam. 6 déc. | 4 | Adaptateur LLM, saisie de l'imprévu, clarification |
| Dim. 7 déc. | 4 | Analyse d'impact structurée, garde-fous |
| Lun. 8 déc. | 5 | Agent → moteur → propositions, choix de variante |
| Mar. 9 déc. | 5 | Modification du plan, application, checklist |
| Mer. 10 déc. | 6 | Suivi de l'avancement et replanification |
| Jeu. 11 déc. | 7 | Évaluation sur scénarios, résultats |
| 12–14 déc. | — | Marge (corrections, rapport, démo) |
