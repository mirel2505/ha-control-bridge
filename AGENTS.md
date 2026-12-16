# Instrucțiuni permanente — HA Control 4.0

## Reluarea proiectului
- Repository-uri: mirel2505/ha-control (Worker, panou, contracte MCP) și mirel2505/ha-control-bridge (Bridge local). Ramura comună: development/4.0.
- Înainte de orice implementare, citește integral AGENTS.md și checkpointul central din Worker: [CHAT_HANDOFF_LATEST.md](https://github.com/mirel2505/ha-control/blob/development/4.0/CHAT_HANDOFF_LATEST.md). Citește și [rezumatul de reluare](https://github.com/mirel2505/ha-control/blob/development/4.0/RESUME_4.0.md), matricea de acoperire din docs/CAPABILITY-COVERAGE-4.0.md și checkpointul Bridge docs/DEV-CHECKPOINT-4.0.md.
- Verifică ramurile și HEAD-urile reale înainte de scriere. Dacă diferă de ultimele commituri consemnate, inspectează diferențele; nu suprascrie progresul și nu repeta loturi deja realizate. Ultimul checkpoint are prioritate asupra notelor istorice. Un commit de documentație poate fi ulterior commitului de implementare.
- Obiectiv: administrare Home Assistant universală și extensibilă, Read, Read/Write și Full Access reale; nu doar lista operațiunilor folosite până acum. Descoperirea nu acordă automat permisiuni. Extinderea trebuie să folosească API-uri native și adaptoare validate, nu shell/proxy arbitrar.
- Lucrează autonom în loturi mari direct în GitHub, grupează mai multe subetape implementabile într-o sesiune, remediază erorile identificate și nu cere confirmarea „continuă” între subloturi; întreabă numai pentru o decizie care schimbă costul, rezultatul sau riscul. Cerință explicită 2026-12-14: fără compilări complete sau CI intermediar până la auditul final; verificările focalizate și salvarea checkpointurilor continuă.

## Protecția producției și economia resurselor
- Fără Work/Codex fără acord explicit. Economisește GitHub Actions; verificări locale/focalizate întâi, CI complet și HAOS izolat la auditul convenit. Evită CI duplicat; [skip ci] pe commituri de dezvoltare unde workflow-urile permit. Nu elimina verificările obligatorii.
- Nu publica versiuni incomplete. Nu modifica main, instalația live, permisiunile sau credențialele fără acord explicit. Nu crea alt Site/plugin/DB și nu introduce Cloudflare. Păstrează D1, chei, conexiuni, configurații, aprobări, istoric, entități și ID-uri. Stabilește rollback pentru orice intervenție live. Publicarea coordonată se face doar după auditul final: Site/plugin existent, validare, apoi Bridge.
- Păstrează compatibilitatea contractelor vechi. Verifică exact permisiunea la pregătire și execuție, planul aprobat local, amprenta/starea, jurnalul persistent și readback. Nu aproba în numele proprietarului; nu reexecuta automat rezultate incerte. Nu expune secrete. Nu declara restaurabilă o operație ireversibilă.
- Panoul final trebuie simplificat: conectare, nivel de acces, cereri de aprobat, istoric/stare; detaliile avansate ascunse sau automate, fără aprobări inutile, dar fără eliminarea protecțiilor necesare.

## Checkpoint obligatoriu după FIECARE lot
Consideră lotul închis numai după salvarea codului și documentației în GitHub și verificarea rezultatului:
1. Actualizează checkpointul local al repo-ului modificat și checkpointul central Worker, inclusiv RESUME_4.0.md. Păstrează istoricul, fără a înlocui informații încă valabile. Pentru loturile care modifică ambele repo-uri, salvează întâi Bridge și apoi Worker; înscrie SHA-urile exacte ale ultimelor commituri de implementare (nu încerca autoreferința SHA a commitului care le documentează).
2. Consemnează data, ramurile, commiturile, obiectivul și ce este implementat, fișiere/adaptoare relevante, decizii și motiv, teste efectiv rulate (mediu, număr, rezultat, limitări), teste doar pregătite, erori și blocaje, compatibilitate/migrare, consum CI verificat, stare publicare/live, următorul pas concret și criteriile de finalizare. Actualizează matricea de acoperire. Niciodată tokenuri, parole, chei sau date brute sensibile în handoff.
3. Procentul este estimare ponderată, nu grad de testare: A 20%, B 25%, C 15%, D 15%, E 15%, F 10%. Indică valorile pe loturi și baza calculului; nu avansa procentul doar pentru documentare.
4. Verifică prin GitHub că ref-urile au avansat la commiturile dorite și că documentele se pot citi de pe development/4.0. În chat: făcut / verificat / procent / urmează / blocaje, plus link către checkpoint.
5. Nu depinde de istoricul conversației. Un chat nou trebuie să poată continua folosind doar repository-urile și documentele. Dacă o cerință/decizie nouă apare în chat, consemneaz-o în checkpoint înainte de închiderea lotului. Nu aștepta ca utilizatorul să solicite un backup.

Acest fișier este regula de lucru, nu o confirmare că toate funcțiile ori testele sunt deja finalizate.


## Override P47 — Owner decisions 2026-12-15
The central Worker AGENTS.md and active docs/POST-RELEASE-PROGRESS-4.0.md govern both repositories: A–H implementation only, I all tests, J release audit/build/publication. No isolated HA/HAOS/Core tests; native acceptance in owner's installation only after coordinated update and exact approvals. No Work/Codex, live changes, access/credential changes or publication without explicit applicable approval. The older A–F grading and isolated-HA references above are historical and superseded.


## Owner reporting and release gate — 2026-12-16 (P84)
Work in large coherent autonomous batches, completing modules before switching unless dependencies require otherwise. Reuse valid evidence and avoid repetitive documentation; record durable checkpoint and next step after each meaningful batch, consolidate shared text. At each session end report previous/current/delta percentage points for every category (including unchanged) and overall, with stable explicit denominator; distinguish implementation, integration/activation, verification and release. Report actual completed work, regression/failed/unrun checks, blockers, resource usage and verified commit; if a denominator is not established, say so instead of inventing a percent. Before build/publication audit every approved requirement since prior release, flags, defaults, disabled/partial/simulated/unwired functions, TODO/FIXME, dead code and regression. No approved feature deferred or disabled without explicit owner agreement; no incomplete release or false PASS. Preserve existing approval/security/rollback rules and agreed no intermediate build/CI/Work restrictions. This is a workflow instruction, not a declaration of completion.


## Owner reporting refinement (P85)
Do not narrate individual implementation steps. Report at the end of a coherent lot or when a decision is needed. Final summary: short text progress bar with explicit verified criterion numerator/denominator, what closed in this session and next steps, actual test/resource status and checkpoint. If a valid denominator is missing, omit percentage. This does not relax previous/actual/delta tracking in the durable checkpoint or publication gates.
