# Verdict labelled set: human check (28 cases)

Each case of `eval/verdict/cases.json` has an expected verdict drafted by AI from its
scores, hours and profile. Write your initials if you agree with the expected verdict,
or the verdict you would expect. Change disagreements in `cases.json`, run
`python eval/verdict/evaluate.py` again, then
`python scripts/review_sheets.py --confirm "<name>" "<name>"`.

| Case | Category | Idea | Profile | Scores (D/C/Df/F/R/L) | Hours | Expected | Why | AW | JA |
|---|---|---|---|---|---|---|---|---|---|
| go-1 | clear_go | Study-group scheduler for university societies | course | 4/3.5/3.5/4.5/5/4 | 150 | GO | real pain in many society posts, few campus-specific tools, fits 192 hours |  |  |
| go-2 | clear_go | Open-source CLI that checks Kubernetes manifests against team policies | portfolio | 3.5/3/4/4.5/5/4.5 | 100 | GO | clear niche, strong learning value, small enough for one person |  |  |
| go-3 | clear_go | Invoice reminders for freelance designers | startup | 4.5/3.5/3.5/4/4/3 | 400 | GO | repeated complaints about late payment, paying users, fits the hours |  |  |
| go-4 | clear_go | Accessibility checker browser extension for student web projects | course | 3.5/3/3.5/4.5/5/4.5 | 140 | GO | useful, safe and well scoped for a course |  |  |
| go-5 | clear_go | Lab-equipment booking app for a university department | course | 4/4/3/4/4.5/3.5 | 170 | GO | a known local problem with almost no competition |  |  |
| go-6 | clear_go | Price tracker for second-hand textbooks | portfolio | 3.5/3/3.5/4/4.5/4 | 110 | GO | students ask for it every term; scraping and alerts teach a lot |  |  |
| nogo-1 | clear_no_go | Another general to-do list app | portfolio | 2/1/1/4.5/5/2 | 60 | NO-GO | the same product exists many times over, nothing new |  |  |
| nogo-2 | clear_no_go | Telemedicine platform with AI diagnosis for rural clinics | startup | 4.5/3/3.5/1.5/1/4 | 2500 | NO-GO | regulated and far too large for two students |  |  |
| nogo-3 | clear_no_go | Self-driving delivery robot for campus | course | 3/3/3.5/1/2/5 | 1500 | NO-GO | needs about 1,500 hours; the team has 192 |  |  |
| nogo-4 | clear_no_go | Social network for pet owners | startup | 1.5/1/1.5/3.5/3.5/3 | 420 | NO-GO | no pain found, crowded, network effects favour incumbents |  |  |
| nogo-5 | clear_no_go | Crypto trading signal bot sold to students | startup | 2.5/1.5/2/3.5/1.5/3 | 300 | NO-GO | legal risk blocks it |  |  |
| nogo-6 | clear_no_go | Clone of a ride-hailing app | portfolio | 2/1/1/2/3/3.5 | 300 | NO-GO | a copy of an existing product and too big for 120 hours |  |  |
| nogo-7 | clear_no_go | Generic chatbot that answers any question | portfolio | 1.5/1/1/4/3/3 | 90 | NO-GO | no problem of its own and the market leaders do it better |  |  |
| border-1 | borderline | Flashcards generated from lecture slides | course | 3/2/2.5/4/4.5/4 | 160 | GO | crowded market, but for a course project it is feasible and teaches a lot |  |  |
| border-2 | borderline | Habit tracker with accountability between friends | portfolio | 2.5/1.5/2.5/4.5/4.5/3.5 | 90 | PIVOT | buildable but crowded; needs a sharper angle |  |  |
| border-3 | borderline | Meal planning for students on a budget | startup | 3.5/1.6/2.5/4/4/3 | 350 | PIVOT | real demand, many competitors; pivot to a niche such as halls of residence |  |  |
| border-4 | borderline | AI resume reviewer for computer-science students | startup | 4/1.6/2/4.5/3.5/3.5 | 300 | PIVOT | strong demand but many existing reviewers |  |  |
| border-5 | borderline | Parking-spot sharing on campus | startup | 3.5/3/3/3/2.5/3 | 450 | PIVOT | needs the university's agreement and enough supply |  |  |
| border-6 | borderline | Journaling app with mood insights | portfolio | 3.5/2/2.5/4/1.6/4.5 | 100 | PIVOT | mental-health data needs care; reduce the data kept |  |  |
| border-7 | borderline | Note-taking app with AI tags | portfolio | 1.6/1.6/2/5/5/5 | 80 | PIVOT | easy and educational, but little demand and a crowded market: add a differentiator first |  |  |
| border-8 | borderline | Timetable clash checker for course registration | course | 2/3/2/5/5/2.5 | 80 | GO | small, safe and useful for a course project |  |  |
| border-9 | borderline | Browser extension that summarises research papers | portfolio | 3.5/1.6/2/4.5/4/4.5 | 100 | PIVOT | useful but many summarisers exist |  |  |
| thin-1 | thin_evidence | Marketplace for renting lab coats | course | 3/3.5/3.5/4/4.5/3 | 150 | INSUFFICIENT_EVIDENCE | two posts on one site |  |  |
| thin-2 | thin_evidence | Tool that turns voice memos into to-do items for nurses | startup | 0/3/3.5/3.5/3/3 | 380 | INSUFFICIENT_EVIDENCE | no evidence of the pain at all |  |  |
| thin-3 | thin_evidence | Carbon tracker for student societies | portfolio | 3/3/3/4/4.5/4 | 100 | INSUFFICIENT_EVIDENCE | scorers unsure on every dimension |  |  |
| thin-4 | thin_evidence | App to swap seminar slots | course | 3.5/4/3/4.5/5/3 | 120 | INSUFFICIENT_EVIDENCE | all evidence from one platform |  |  |
| thin-5 | thin_evidence | Plant-watering reminders with sensors for dorms | portfolio | 2.5/3/3/3.5/4.5/4.5 | 110 | INSUFFICIENT_EVIDENCE | few sources and the scorers are unsure |  |  |
| thin-6 | thin_evidence | Lost-and-found board for a campus | course | 3/3/2.5/4.5/4.5/3 | 100 | INSUFFICIENT_EVIDENCE | just enough sources, but the scorers are barely confident |  |  |
