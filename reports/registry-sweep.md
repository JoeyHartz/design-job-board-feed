# Registry sweep (dry run)

Generated 2026-12-05T14:33-06:00 by `scripts/registry_sweep.py`. Dry run: nothing was queued for the "Watchlist changes to review" issue. Registry: career-ops commit `dab4bd1`, 48635 boards.

| | Boards |
|---|---:|
| In the registry | 48635 |
| On job systems this repo can't read (not fetched) | 7458 |
| Already on the watchlist, proposed or rejected (not fetched) | 220 |
| Listed twice in the registry | 0 |
| Left out by --limit 500 | 40457 |
| **Read** | **500** |
| …answered | 432 |
| …failed (see below) | 68 |
| …with at least one design title | 83 |
| …ranked: an entry-level design title and a program signal | **12** |
| Still queued (a lane was stopped or the run was interrupted) | 0 |

## Timing

Estimated full sweep at the measured rates: **6.0 hours** (the slowest lane; lanes run side by side).

| Session | Started | Ended | Boards | Outcome |
|---:|---|---|---:|---|
| 1 | 2026-12-05T14:30:29-06:00 | 2026-12-05T14:31:01-06:00 | 206 | interrupted |
| 2 | 2026-12-05T14:31:07-06:00 | 2026-12-05T14:33:08-06:00 | 294 | finished |

## Ranked

In-scope signal first: titles naming an entry level, then titles using a program word from the scope lists in `config/criteria.md`; region (Chicago, then the Midwest) breaks ties. Programs and segment are suggestions for the approver to check.

| # | Employer | Board | Level / design / all jobs | Programs | Segment | Region | Sample design titles | Check |
|---:|---|---|---|---|---|---|---|---|
| 1 | `karl-lagerfeld` KARL LAGERFELD | lever: [board](https://api.eu.lever.co/v0/postings/karllagerfeld?mode=json) | 3 / 4 / 63 | GD, ID | — |  | Menswear Design Intern - RTW; Retail Brand Marketing Intern; Visual Merchandising Intern; Manager Design KARL LAGERFELD JEANS |  |
| 2 | `blizzard-entertainment` Blizzard Entertainment | phenom: [board](https://careers.blizzard.com) | 3 / 7 / 52 | GD | Media, entertainment and hospitality |  | Blizzard 2027 Summer Internships - Game Design (Systems Design); Blizzard 2027 Summer Internships - Game Design (Card Design); Blizzard 2027 Summer Internships - Animation; Voice Over Designer \| STARCRAFT \| Irvine, CA; Principal Encounter Designer, STARCRAFT \| Irvine, CA |  |
| 3 | `garrett-motion` Garrett Motion | oraclecloud: [board](https://ehth.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001) | 2 / 2 / 82 | GD | — |  | Graphics Design Intern; International Internship Czech Republic 2027- INTERNSHIP IN TURBINE FLOW CONTROL DESIGN AND ANALYSIS |  |
| 4 | `jacquemus` JACQUEMUS | lever: [board](https://api.eu.lever.co/v0/postings/jacquemus?mode=json) | 2 / 3 / 45 | GD | Design studios and agencies |  | CDI - DESIGNER JUNIOR JERSEY (H/F); OPERATIONS ASSOCIATE - MIAMI DESIGN DISTRICT; CDI - CREATIVE DESIGNER - BRAND CONCEPTS (H/F) |  |
| 5 | `boston-consulting-group` Boston Consulting Group | phenom: [board](https://careers.bcg.com) | 1 / 24 / 957 | GD, UX | Media, entertainment and hospitality | Chicago | Delivery ​AI UX Design Intern; Regional Creative Manager - Design Studios; Senior Creative (Hybrid) - Design Studios; Digital Manager - Design Studios; Creative Manager - Design Studios |  |
| 6 | `abrio-gmbh` ABRIO GmbH | recruitee: [board](https://abriogmbh.recruitee.com) | 1 / 5 / 16 | GD, UX | — |  | (Junior) UX/UI Designer (m/w/d); Werkstudent UX/UI Design (m/w/d); Praktikum UX/UI Design (m/w/d); Lead Brand & Growth Marketing Manager B2B (w/m/d); B2B Brand- & Growth-Marketing-Manager (m/w/d) | name differs |
| 7 | `onsemi` onsemi | oraclecloud: [board](https://hctz.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001) | 1 / 22 / 691 | GD, ID | Medical, industrial and building products |  | Intern in Digital RTL design and automation; INTERN_Package Design Drawing Support; IC Design Team Manager - Digital Compute Team; Experienced Analog IC Designer; Analog Design Architect |  |
| 8 | `1101-marketing` 1101 Marketing | smartrecruiters: [board](https://api.smartrecruiters.com/v1/companies/1101Marketing/postings) | 1 / 1 / 6 | GD | — | Midwest | Brand Marketing - Entry Level Management |  |
| 9 | `1-atelier` 1 Atelier | smartrecruiters: [board](https://api.smartrecruiters.com/v1/companies/1Atelier/postings) | 1 / 1 / 2 | GD | — |  | Graphic Design Intern |  |
| 10 | `21torr` 21TORR | personio: [board](https://21torr.jobs.personio.de) | 1 / 1 / 4 | UX | Software and digital |  | Intern Design UI/UX (m/w/d) | name differs |
| 11 | `birkenstock-group` BIRKENSTOCK Group | phenom: [board](https://careers.birkenstock-group.com) | 1 / 2 / 50 | GD | — |  | Intern Brand Activation MEA (m/f/d); Director (m/f/d) Product Design |  |
| 12 | `engel-and-v-lkers` Engel & Völkers | lever: [board](https://api.eu.lever.co/v0/postings/engelvoelkers?mode=json) | 1 / 1 / 335 | GD | — |  | Graphic Designer & Content Creator Intern Engel & Völkers Belgium |  |

## Design titles, not ranked (top 50 by design titles)

Boards with a design title but no entry-level title or no program word. Not proposed; listed so nothing is dropped silently.

| Employer | Board | Design / all jobs | Why | Sample design titles |
|---|---|---|---|---|
| Bon Secours | phenom: [board](https://careers.bonsecours.com) | 19 / 944 | no entry-level title | Physical Therapy Assistant — In Motion Physical Therapy — Portsmouth Blvd; Physical Therapist (PT) - In Motion Physical Therapy - Harbour View; Physical Therapy Assistant - In Motion Physical Therapy, Clearfield Ave.; Rehabilitation Technician — In Motion Physical Therapy — Redmill; Rehabilitation Technician - In Motion Physical Therapy, Clearfield Ave. |
| Uber | oraclecloud: [board](https://iaziqy.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/UberCareers) | 17 / 914 | no entry-level title | Business Affairs Lead - Marketing & Creative; Learning Experience Designer; Product Designer II - Uber Eats, Ads Consumer Experiences; Senior Product Designer; Product Designer II - Uber Eats, Advertiser Experiences |
| Cirrus Logic | lever: [board](https://api.eu.lever.co/v0/postings/cirrus?mode=json) | 11 / 129 | no program signal | 2027 Internship -  Layout Design; Design Verification Manager; Mixed Signal IC Layout Designer; Mixed Signal IC Layout Designer (JO - 50025829); Mixed Signal IC Layout Designer (RS - 64001548) |
| Brooks Sports, Inc | phenom: [board](https://careers.brooksrunning.com) | 7 / 45 | no entry-level title | Footwear Designer II, Inline; Apparel Graphic Designer; Visual Merchandising Manager; Praktikant*in Brand Marketing (Social Media, CRM, Influencer Marketing, PR, Community & Events) DACH; Senior Apparel Innovation Designer, Advanced |
| 1SP Agency | personio: [board](https://1sp-agency.jobs.personio.de) | 5 / 169 | no entry-level title | Brand Expert Manager (m/w/d) für SharkNinja; Lighthouse Brand Expert für SharkNinja (m/w/d) in Vollzeit; Project Manager Brand Activation – Retail & Events (m/w/d) |
| 1X | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/1x) | 5 / 121 | no entry-level title | CAD Sculptor; Staff Model Maker, Machining ; Executive Business Partner - Chief Design Officer; Workstation Design Technician; Infrastructure Manager- Design & Construction |
| AAON | workday: [board](https://aaon.wd108.myworkdayjobs.com/AAON) | 4 / 168 | no entry-level title | Electrical Design Supervisor; Production Graphic Designer; Electrical Designer II; Electrical Designer III |
| 11 bit studios | recruitee: [board](https://11bitstudios.recruitee.com) | 3 / 8 | no entry-level title | Expert 3D Technical Animator (Unannounced Project); Level Designer (Unannounced Project); Lead Designer (Unannounced Project) |
| 1KOMMA5° | personio: [board](https://1komma5grad.jobs.personio.de) | 3 / 354 | no entry-level title | (Senior) Product Designer (m/f/d); Working Student - AI Product Designer (m/f/d); Working Student Designer (Design System) – Heartbeat AI (m/f/d) |
| 42dot | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/42dot) | 3 / 114 | no entry-level title | Senior Product Designer (Connect); Senior Product Designer (App Market); Brand Designer |
| 4DS Corp | smartrecruiters: [board](https://api.smartrecruiters.com/v1/companies/4DSCorp/postings) | 3 / 10 | no entry-level title | E-Commerce Creative Director; Amazon Marketplace Brand Manager; 平面設計/美術編輯 Graphic Designer [遠程/Remote] |
| A2H | breezy: [board](https://a2h.breezy.hr) | 3 / 19 | no entry-level title | Civil Designer; Plumbing Designer |
| Actemium UK | teamtailor: [board](https://actemiumuk.teamtailor.com) | 3 / 47 | no program signal | ACTEMIUM Design - Electrical, Control & Instrumentation (EC&I) Degree Apprentice; ACTEMIUM Design - Junior Project Manager; ACTEMIUM Design - Register your interest |
| Blackbaud | phenom: [board](https://careers.blackbaud.com) | 3 / 96 | no entry-level title | Vice President, Brand; Sr Manager, Brand Content & Thought Leadership; Vice President, Change Management & Organization Design - Remote Flex |
| 0G Labs | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/0g) | 2 / 6 | no entry-level title | Product Designer; Brand Designer |
| 1Huddle | smartrecruiters: [board](https://api.smartrecruiters.com/v1/companies/1huddle/postings) | 2 / 9 | no entry-level title | Graphic Designer; Instructional Designer |
| 1stopbedrooms | smartrecruiters: [board](https://api.smartrecruiters.com/v1/companies/1stopbedrooms/postings) | 2 / 9 | no entry-level title | UI/UX Designer; Visual Designer |
| 3st kommunikation | personio: [board](https://3st-kommunikation.jobs.personio.de) | 2 / 2 | no entry-level title | Pflichtpraktikum Design - ab Februrar/März 2027; Pflichtpraktikum UX/UI Design - ab März 2027 |
| 60 seconds to napoli Holding GmbH | recruitee: [board](https://60secondstonapoli.recruitee.com) | 2 / 96 | no entry-level title | Social Content & Creative Lead (m/w/d); Head of Social Media / Creative Director  (m/w/d) |
| A Place for Mom | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/a-place-for-mom) | 2 / 29 | no entry-level title | Lead Product Designer, Family Experience; Staff Product Designer, Family Experience |
| Aaru | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/aaru) | 2 / 37 | no entry-level title | Product Designer; Brand Designer |
| Abby Care | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/abby-care) | 2 / 30 | no entry-level title | Product Designer; Senior Product Designer |
| Academy of Art University | workday: [board](https://academyofartuniversity.wd5.myworkdayjobs.com/Academy_of_Art) | 2 / 11 | no entry-level title | Art and Design Instructors (part-time) (on-site); Art and Design Instructors (part-time) (remote) |
| Academy of Digital Industries | recruitee: [board](https://academyofdigitalindustries.recruitee.com) | 2 / 7 | no entry-level title | Interior Design Mentor GEO; Mentor Graphic Design GEO |
| ArcelorMittal Poland | oraclecloud: [board](https://emfg.fa.em4.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_4001) | 2 / 787 | no entry-level title | Responsable de Compte Local (LAM) Packaging – France St Denis (80055601); Process Optimization and Digital Solutions Design |
| Asobo Studio | lever: [board](https://api.eu.lever.co/v0/postings/asobostudio?mode=json) | 2 / 6 | no entry-level title | Level Designer H/F (Projet narratif non annoncé); Technicien Motion Capture H/F |
| Aspen Custom Electronics, Inc. | rippling: [board](https://ats.rippling.com/aspen-custom-electronics-inc/jobs) | 2 / 3 | no entry-level title | Audio Visual Technician; Audio Visual Technician II |
| BENTELER | successfactors: [board](https://career.benteler.jobs) | 2 / 130 | no entry-level title | Manager (m/w/d) IT Infrastructure Solution Design; Tool Design Expert Cold-Forming (m/w/d) |
| Broward Health | phenom: [board](https://careers.browardhealth.org) | 2 / 726 | no entry-level title | Director Design & Construction; Coordinator Capital Procurement Design & Construction |
| Fortinet | oraclecloud: [board](https://edel.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001) | 2 / 1106 | no entry-level title | Firmware Design Developer; Instructional Designer & Curriculum Developer |
| 01 Systems | smartrecruiters: [board](https://api.smartrecruiters.com/v1/companies/01Systems/postings) | 1 / 6 | no entry-level title | UI Designer |
| 0x | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/0x) | 1 / 4 | no entry-level title | Senior Brand Designer |
| 115 Ventures | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/115ventures) | 1 / 2 | no entry-level title | Senior Creative Strategist (DTC / eCommerce) |
| 1915 South / Ashley | workable: [board](https://apply.workable.com/1915-south-ashley) | 1 / 55 | no entry-level title | Manager, Visual Merchandising |
| 1Password | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/1password) | 1 / 72 | no entry-level title | Manager, Product Design (Apono) |
| 23andMe Research Institute | rippling: [board](https://ats.rippling.com/23andme/jobs) | 1 / 11 | no entry-level title | Senior / Principal Brand Designer |
| 2Spicy Entertainment GmbH | personio: [board](https://2spicy-entertainment-gmbh.jobs.personio.de) | 1 / 6 | no entry-level title | (Senior) Marketing Specialist (m/w/d) – Design & Content Creation |
| 360Volt GmbH | personio: [board](https://360volt-gmbh.jobs.personio.de) | 1 / 24 | no entry-level title | Product Owner (m/w/d) mit UI/UX-Research-Background ab dem 01.10.2026 |
| 3i Members | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/3imembers) | 1 / 7 | no entry-level title | Senior Manager, Brand & Sponsorships |
| 3ive | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/3ive) | 1 / 3 | no entry-level title | Founding Product Designer |
| 4th & Reckless | workable: [board](https://apply.workable.com/4th-and-reckless) | 1 / 2 | no entry-level title | Senior Designer -The Frolic- Mat cover 9-12 month contract |
| 7AM Enfant Inc. | breezy: [board](https://7am-enfant-inc.breezy.hr) | 1 / 1 | no program signal | Academic Fashion Design Internship |
| 829 Studios | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/829studios) | 1 / 18 | no entry-level title | Brand & UI Design Contractor |
| 9D Technologies | workable: [board](https://apply.workable.com/9dtechnologies-1) | 1 / 5 | no entry-level title | Creative Designer |
| 9fin | ashby: [board](https://api.ashbyhq.com/posting-api/job-board/9fin) | 1 / 35 | no entry-level title | Senior Product Designer |
| Aalo Atomics | rippling: [board](https://ats.rippling.com/aalo-atomics/jobs) | 1 / 75 | no entry-level title | Mechanical Designer / Draftsman |
| ABC Fitness | workday: [board](https://abcfinancial.wd5.myworkdayjobs.com/ABCFinancialServices) | 1 / 41 | no entry-level title | UX/ UI Designer Pleno |
| ABC Imaging | breezy: [board](https://abc-imaging.breezy.hr) | 1 / 77 | no entry-level title | Graphic Installer |
| ABeam Consulting (Singapore) | jazzhr: [board](https://abeamconsultingsingapore.applytojob.com/apply) | 1 / 62 | no entry-level title | Senior Business Analyst, UAT Test Design Lead (for Banking Industry) |
| Absolutely Beautiful Flowers | workable: [board](https://apply.workable.com/absolutelybeautifulflowers) | 1 / 3 | no entry-level title | Floral Designer at Absolutely Beautiful Flowers |

## Failed reads

| Job system: error | Boards |
|---|---:|
| greenhouse: URLError | 33 |
| workday: HTTPError | 16 |
| personio: HTTPError | 10 |
| successfactors: ValueError | 6 |
| phenom: PartialRead | 1 |
| oraclecloud: ValueError | 1 |
| lever: HTTPError | 1 |
