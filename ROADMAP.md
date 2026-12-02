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
- [x] Page de connexion / création de compte (mot de passe)
- [x] Assistant de première connexion : cours → EDT hebdo → heures d'étude (pré-remplies) → engagements fixes (facultatif)
- [x] Gestion des cours et de l'emploi du temps hebdomadaire (page Timetable)
- [x] Gestion des heures d'étude et des engagements fixes (job, sport, examens…)
- [x] Gestion des tâches (création, modification, suppression, dépendances, filtres)
- [x] Vue d'ensemble : 7 prochains jours, tâches en attente (cocher = fait), actions de rattrapage

**Livrable :** application Streamlit utilisable sans IA.

### Phase 3 – Moteur de planification (M4) · FR5
- [x] Calcul des créneaux libres à partir de l'EDT hebdo et des engagements fixes
- [x] Score de priorité : type, urgence de la deadline, durée, dépendances
- [x] Placement « une tâche = un créneau » en respectant deadlines et dépendances
- [x] Détection et explication des conflits (aucun créneau assez long, deadline impossible…)
- [x] Génération de 2–3 variantes (ex. « deadlines d'abord », « charge étalée », « rattrapage intensif »)
- [x] Respect des blocs verrouillés par l'étudiant
- [x] Tests pytest complets (contraintes, dépendances, conflits) + validateur indépendant des plans
- [x] Page Planner pour générer et comparer les variantes (choix/application en phase 5)

**Livrable :** moteur testé, utilisable seul.

### Phase 4 – Agent IA (M3) · FR2, FR3
- [x] Couche d'adaptation LLM : API LUXIA du cours (gpt-4.1-mini) + mode « mock » hors ligne (défaut, aucun crédit)
- [x] Bouton « Report a disruption » toujours visible dans la barre latérale → conversation avec le LLM
- [x] Saisie de l'imprévu en langage naturel
- [x] Boucle de questions de clarification quand une information essentielle manque
- [x] Analyse d'impact en sortie structurée (JSON) : tâches touchées, deadlines à risque, actions de rattrapage
- [x] Distinction « confirmé » / « hypothèse », aucune deadline inventée, aucun contact automatique de tiers
- [x] N'envoyer au LLM que les données nécessaires

**Livrable :** agent qui transforme un imprévu en liste structurée de tâches et d'actions.

### Phase 5 – Flux de rattrapage complet · FR4, FR6
- [x] Enchaînement agent → moteur → 2–3 propositions expliquées
- [x] Choix d'une variante par l'étudiant (seule la version choisie s'affiche ensuite)
- [x] Modification : glisser-déposer dans un calendrier, vérification, verrouillage 🔒, « Re-plan around my changes »
- [x] Application du plan validé au planning (Planner + agenda de l'Overview)
- [x] Calendrier semaine avec code couleur (cours, engagements, examens, heures d'étude, tâches, rattrapage) — aussi sur Timetable
- [x] Checklist de rattrapage par imprévu sur l'Overview (tâches + actions, progression, clôture)

**Livrable :** scénario de rattrapage de bout en bout dans l'interface.

### Phase 6 – Suivi et adaptation · FR7
- [x] Marquer une tâche comme faite / non faite
- [x] Modifier ses disponibilités
- [x] Replanification à la demande
- [x] Ajustements interprétés par le LLM et validés par l'étudiant : capacité réduite (h/jour), indisponibilité, plage d'étude restreinte, priorité, changement de deadline ou de durée
- [x] Vérification des changements avant confirmation : alerte si contradiction avec les deadlines, limite minimale proposée en un clic, rappel « demander un délai » ajouté à la checklist
- [x] Bilan des séances passées (fait / en partie / pas fait) et détection des conflits après un changement d'emploi du temps

**Livrable :** le plan s'adapte à l'avancement réel.

### Phase 7 – Évaluation (M5)
- [x] Scénarios : cours manqué, devoir en retard, disponibilités réduites
- [x] Critères : couverture des actions, faisabilité des plans, adaptabilité, fiabilité de l'information
- [x] Consignation des résultats : `python -m evaluation.run` → evaluation/results/report_mock.md (48/48 en mock)
- [ ] Relancer l'évaluation avec le vrai modèle : `python -m evaluation.run --provider luxia --use-credits`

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
