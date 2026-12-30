# Actuele status

- Migratie 0197_loopland_papendal voegt de tweede LLG-kleurstelling toe. De bestaande stijl blijft standaard. Tests staan in core.tests_coach_settings_autosave.

- Model F fietsvermogen voor Garmin, COROS en Polar. Migratie 0196_cycling_ftp voegt een optionele FTP toe. Bronverwerking en zoneberekening staan in core/cycling_power.py. Tests in core.tests_cycling_power gebruiken gesimuleerde brondata.

Atleetexport en gecontroleerd verwijderen staan in core/athlete_archive.py en core/views/athlete_data.py. De Excel-export gebruikt openpyxl. Geen migratie nodig. Regressies staan in core.tests_athlete_data. De koppeling van profielen aan logins blijft naamgebaseerd.

- 27 november — De losse Watch Training-regels zijn uit Quick Coach Report gehaald. Het klokje blijft bij de training beschikbaar.

- 26 november — Garmin E toont één doorlopend Alternative-blok vanaf één minuut als minuten en seconden (bijvoorbeeld 19′14″), ook zonder bruikbare lapzone. De exacte meetduur blijft in de Watch-gegevens. Een oude secondenpreview kan bij heropenen worden herberekend.

- 24 november — Het Garmin E-klokje leest meerdere gevalideerde werkreps rechtstreeks uit de opgeslagen lapmarkeringen. Gemengde sets en een apart slotblok blijven samen zichtbaar, ook bij bestaande trainingen met die markeringen.

- 24 november — Bij een herhaalverzoek kan Garmin E de laatste expliciete setnotatie uit de gebruikersberichten opnieuw toepassen. Een ongeldige koppeling geeft een concrete melding.

- 24 november — Garmin E kan expliciete gemengde afstandssets als presentatie bewaren wanneer ze één unieke aaneengesloten reeks gecontroleerde werkreps aanwijzen. Setgrenzen kunnen een reeks gelijke afstanden splitsen.

- 24 november — Garmin E verwerkt een expliciet verzoek om hartslagzones voor lange blokken op de bestaande gecontroleerde lapindeling, met de Auto-grens van 400 m of 50 s. Expliciete zones blijven behouden.

- 24 november — Garmin E beantwoordt waarom-vragen zonder voorstelcontrole. Gerichte, valide zonecorrecties gebruiken de gecontroleerde lapindeling. Sprintcorrecties vanuit de gemeten preview behouden tempo als zonebasis.

- 24 november — Garmin E kan een unieke korte werkgroep corrigeren van bijvoorbeeld 4×50 m naar 4×70 m Z6, ook met expliciete lapnummers. De volledige meetvalidator blijft gelden.

- 24 november — Quick Coach Report toont nu `Watch Training` wanneer een persoonlijke training binnen het gekozen uren-/dagvenster dezelfde `watch_a`–`watch_e`-bron heeft die het klokje in Athlete Diary en Individual Planning aanstuurt. Dit omvat ook een planned slot met bewaarde Watch-snapshot en zichtbaar klokje. De regel bevat naam, datum, AM/PM en Polar A/B of Garmin C/D/E. Regressie dekt actieve horlogebron, planned zonder Watch-versie, planned met Watch-snapshot, oud slot en private atleet.

- 24 november — Quick Coach Report toont nu ook `Important Evaluation`: fitness 🟠/🔴 of meer dan 30 tekens evaluatietekst. De regel bevat naam, datum, AM/PM, bolletje en volledige tekst. Dezelfde uren-/dagbegrenzing en trainingsrapportrechten als het rapport blijven gelden; regressies dekken geel, rood, lange groene tekst, exact 30 tekens, lege tekst, tijdvenster en private atleten.

- 24 november — Quick Coach Report heeft zijn eerste werkende melding. De schuif kiest 24–168 uur in stappen van 24 uur. Zowel het vital-event als de vitaldatum moeten binnen het gekozen venster vallen; daardoor toont 24 uur geen vandaag geïmporteerde oude vitaldatum. Atleten met een relatieve vitalsscore ≤ -5 verschijnen als `Naam: Relative Vitals Warning SCORE`; de score hergebruikt exact de vier kleurklassen uit het Vitals-tabblad. Langere vensters reconstrueren ook de dagstand van eerdere events en tonen iedere waarschuwingsdag afzonderlijk met datum. Regressie dekt Juan Zijderland op -12, herstel vandaag na een waarschuwing gisteren, twee afzonderlijke waarschuwingsdagen, een recent geïmporteerde oude vital, de drempel en afscherming van niet-toegankelijke atleten.

- 24 november — De vierde Staff Team Overview-tegel heet `Quick Coach Report` en verwijst niet naar Daily Coach Overview; DCO zelf blijft via Planning beschikbaar.

- 24 november — De startpagina van Staff Team Overview volgt nu de normale MiLa/Planning-opmaak: dezelfde brede contentmaat en sectierand, paarse zware tegeltitels, ronde pictogrammen en responsief drie/twee/één kolommen. De bestaande overzichtsbestemmingen en de kleine Log-tegel zijn bij deze stijlaanpassing functioneel ongewijzigd.

- 24 november — Garmin E Combine haalt een opgeslagen en gevalideerde Main nu ook op wanneer de verse gemeten bronpreview een lege Main-beschrijving heeft. Daarmee kan een in Chat opgebouwde Main zoals `30×45s ...` met een losse WU/CD-opname worden gecombineerd; de server blijft dezelfde gebruiker, atleet, opname en lapfeiten eisen.

- 24 november — Garmin E past expliciete vervolgcorrecties zoals `maak van de werkblokken Z2` nu server-side toe op alle gecontroleerde werkreps. Een regressie met 12×2 minuten bewaart warming-up, rustige tussenlaps, langere blokpauze, overgang en cooldown en wijzigt uitsluitend de werkzone.

- 24 november — Garmin E past een ondubbelzinnige vervolgcorrectie `maak er Z6 van in plaats van Z3>Z4` nu toe wanneer alle gecontroleerde Main-reps afstanden van 25 tot onder 100 m hebben. Regressie voor `2×(8×85 m ... p42) sp283` bewaart alle zestien werkreps, herstel-laps en setpauze en verandert uitsluitend de werkzone naar Z6.

- 24 november — De nutteloze atletennamenlijst op de startpagina van Staff Team Overview is verwijderd. Vier hoofdtegels openen Vitals, Information Quality, Injury/Issue Overview en Training / Quick Coach Report; Log staat kleiner onderaan. Detailpagina's keren met Overview terug naar de tegelpagina.

- 21 november — Individual Plans ondersteunt in de Weeks-dropdown nu ook 12, 26 en 100 weken. De server accepteert precies 1–5, 12, 26 en 100; navigatie behoudt de gekozen lengte.

- 21 november — Athlete Diary heeft `Start week` in plaats van Year en toont vanaf die maandag 53 weken. Previous/Next week lopen door over jaargrenzen; bestaande `year=`-links blijven compatibel.

- 19 november — `Previous week` en `Next week` in Athlete Diary verschuiven het volledige gekozen History-venster telkens één kalenderweek. Deze eerdere jaargebonden navigatie is op 21 november vervangen door een rollende startweek.

- 19 november — Garmin E kan een variabele Alternative-werkreeks met gelijke herstelduur nu als één korte Main-preview tonen, bijvoorbeeld `1×(12' - 10' - … - 1') Z2>Z3 p1`, in plaats van ieder Work/Recovery-blok te herhalen. Een expliciet zonebereik wordt geaccepteerd wanneer alle gemeten werkzones binnen het bereik vallen en beide grenzen werkelijk voorkomen. Alle individuele gemeten laps, HR-zones en seconden blijven onder de compacte tekst bewaard.

- 19 november — Een gecontroleerde Garmin E-preview met een gemengde korte sprintset in compacte `1×(60 m // 70 m // …) Z6`-notatie kan nu werkelijk via `Use AM/PM` worden opgeslagen. De algemene Main-parser accepteert `//` binnen sethaakjes als opeenvolgende atomen. Watch-parsefouten geven voortaan HTTP 400 terug in plaats van een schijnbaar succesvolle herlaadactie met de oude training.

- 19 november — Watch `Use AM/PM` bewaart nu naar het plan dat het gekozen Diary-dagdeel werkelijk toont. De browser stuurt het `data-plan-id` van het doelvak mee; eerder ontbrak dit en kon de server bij atleten met meerdere toegankelijke plannen een ander plan kiezen, waardoor de correcte Garmin E-preview na herladen niet zichtbaar werd. De planselectie leest uitsluitend het doelvak en gebruikt geen variabele uit de afzonderlijk afgeschermde trainingspopup-scriptcontext.

- 19 november — Expliciete Garmin E-correcties kunnen nu een unieke gemengde sprintreeks of eenduidige herhaalde groep onder 100 m volledig naar Z6 verhogen. Zowel `60m-70m-…` als de gewenste `60m//70m//…` wordt geaccepteerd; de preview gebruikt compact `1×(… // …) Z6`, terwijl de gemeten recovery-laps intern recovery blijven. Selectie gebeurt op de hele chronologische afstandsreeks of het exacte aantal gelijke reps; reeds correcte Z6-reps en 1–2 lager afgeleide reps mogen samen worden overschreven. Een tegenstrijdig AI-antwoord wordt na succesvolle lokale toepassing vervangen door een feitelijke bevestiging. 73 Garmin E-/structuurtests, check en migratiecheck slagen.
- 19 november — Strength-minuten vormen nu Z7: expliciete minuten uit Strength worden per week opgeteld in Diary en Individual Plans en vallen in Stats onder ALT, inclusief een afzonderlijke ALT Z7-reeks. Z7 is middengrijs en beïnvloedt geen loopkilometers.

- 19 november — Een volledig expliciete compacte Alternative-notatie wordt nu werkelijk als previewvoorstel toegepast in plaats van door Garmin E alleen in proza herhaald. Algemene vorm: WU, willekeurig herhaald tijd/zone-paar, optionele losse tijd/zone-slotblokken en CD. Iedere stap moet exact chronologisch op alle gemeten laps passen en doorloopt daarna de bestaande validator. Geen specifieke 59×45/30-regel. Twee verschillende structuurtests en een echte chatendpointtest inbegrepen; 43 Garmin-E-tests, check en migratiecheck slagen.
- 19 november — Garmin E toont Chat/Analyze nu ook werkelijk in de activiteitspopup voor geldige gemeten hardlooplaps wanneer de vaste preview nog `No clear main section detected` geeft. Zowel de servervrijgave als de aparte browservoorwaarde accepteren bruikbare laps zonder vooraf herkende Main. Alleen Chat/Analyze verschijnt in die toestand; Use/Add volgt pas na een volledig gecontroleerd voorstel.
- 19 november — Alternative-chat ondersteunt nu algemene expliciete duur-zonelabels (`45″ = Z1`, `30 sec = Z2`, minuten eveneens). De oplossing bevat geen speciale herkenning voor 121 laps of een 59×45/30-patroon. Labels gelden alleen voor blokken met de passende gemeten duur; alle laps, rollen, volgorde en tijden blijven door de gewone volledige voorstelvalidator gecontroleerd. Hierdoor kan een compact voorstel zones uit een expliciete gebruikerscorrectie gebruiken zonder die opnieuw aan de afgeleide HR-meerderheid af te wijzen. 40 Garmin-E-tests en `manage.py check` slagen.
- 19 november — Pure COROS-gebruikers kunnen nu direct in de COROS-kaart op Hardware afzonderlijk toestemming geven voor optionele OpenAI-analyse van hun FIT-opnames en die weer intrekken. De toestemming is van de achterliggende COROS-accountpagina naar het zichtbare Hardware-overzicht verplaatst. Voorheen stond zij alleen op Garmin uploads en vereiste de backend ten onrechte ook dat uploadrecht. Alleen de atleet kan wijzigen; verbinden zelf geeft geen AI-toestemming. De analysemelding is bronneutraal gemaakt. Geen migratie. 79 gerichte COROS/Garmin/E-tests, check en migratiecheck slagen.
- 19 november — Stats onthoudt naast de vier kolomkeuzes nu ook de gekozen sorteervolgorde per ingelogde trainer. Athlete herstelt alfabetische sortering; een meetkolom herstelt aflopende sortering. Gedeelde coachweergaven blijven gescheiden. Migratie 0164. Validatie: 35 gerichte tests, check en migratiecheck geslaagd.
- 19 november — Vervolg Stats-overzicht: de vijf benodigde kalenderweken worden per atleet nu in één gegevensronde geladen in plaats van drie herhaalde rondes. De tabelkop is compacter gemaakt: selector en klein sorteerpijltje staan op één regel, de losse tekst `Sort` is verwijderd en kolomkop/rijhoogtes zijn aangescherpt. 35 gerichte tests, `manage.py check` en migratiecheck slagen. Visuele eindcontrole doet de eigenaar zelf.
- 19 november — Stats-atletenoverzicht heeft nu vier per trainer onthouden meetkolomselectors. Beschikbaar: huidige/vorige week km, huidige/vorige week ALT-minuten, totaal en Z1–Z6 km over de laatste vier weken, en total ACWR volgens dezelfde huidige-week/vier-voorwekenberekening als de detailgrafiek. De standaard blijft huidige/vorige week km; lege posities en aflopend sorteren worden ondersteund. Voorkeuren van gedeelde trainers blijven van elkaar gescheiden. Migratie 0163. Validatie: 34 gerichte tests, `manage.py check` en migratiecheck geslaagd.

Laatste functionele wijziging: `0d77b75` (19 november), gepusht naar `main`: Stats onder coach-Views, direct weekoverzicht zonder atleetselectiestap of ontwikkellabel. 32 gerichte tests, Django-check en mobiele/desktopcontrole geslaagd; geen migratie. Navigatie, rechten en selectiegedrag zijn bijgewerkt in FEATURES, UI_RULES, USER_ROLES en DEVELOPMENT. De actuele korte overdracht staat bovenaan START_HERE. Push is bevestigd; Render-uitrol nog niet onafhankelijk gecontroleerd.

- 19 november — Stats verplaatst van Under Dev naar Views op de coachhoofdpagina. Direct alle toegankelijke atleten van de actieve coach; selectiestap en selectie-opslag in Stats verwijderd. Oude selectieparameters hebben geen filtereffect. DCO-selecties blijven behouden voor DCO. Sortering en individuele grafiek blijven beschikbaar. Geen migratie of wijziging van de afstandsberekeningen. Gerichte tests: TrainerStatsTests en tests_under_dev; visueel gecontroleerd op390/1440px.

Documentatie-audit 19 november: laatste functionele commit `977676f`. De actuele koppelingen, gebruikersstappen, verificatiestatus en open vitalmapping staan samen in [INTEGRATIONS.md](INTEGRATIONS.md). Onderstaande gedateerde regels zijn historie; een oudere melding “live nog te testen” vervangt geen latere bevestiging. De eigenaar bevestigde inmiddels de COROS-koppeling, FIT-import en automatische import. mySASY blijft op echte responsinhoud te controleren; een succesvolle Render-deploy/configuratie is hier niet onafhankelijk geverifieerd. De eerdere algemene bewering dat mySASY geen gewenste vitals kan leveren is gecorrigeerd naar “nog te verifiëren via de API”.

Overige recente wijzigingen zijn tegen commits en code nagelopen: progressieve Watch-kleuren; Stats-ALT-bediening gelijkwaardig aan loopzones; Strength-waarschuwing/archief; LT1/LT2-invoer zonder rekenfunctie; behoud van horlogemetingen bij extra CD; chat-scroll na layout; blijvende expliciete E-lapzones en compacte Alternative; rust bij tempo trager dan10:00/km; Base Planning-resolutie bij Watch-opslag; rep/pauzeherkenning onafhankelijk van wisselende zones; Combine zonder heranalyse van gecontroleerde Main; klokje bij watch_e. Er is nog geen algemene zelflerende E-pipeline. De beschrijvingen en relevante reken-/rechten-/UI-afspraken blijven in FEATURES, DATA_RULES, USER_ROLES en UI_RULES.

- 19 november — Op de mySASY-coachpagina staat `API test data · coach only` met een POST-knop om de volledige `/measurements`-respons van de gekoppelde atleet te inspecteren, inclusief onbekende velden. Credentials worden vóór opslag verwijderd; de respons staat uitsluitend in de coachcontext, binnen dezelfde atleet-/vitalsrechten. Eén test per tien minuten, met de bestaande gedeelde maandlimiet. De cache toont ook een lege respons als `[]`; fouten behouden de vorige succesvolle test. Geen Daily-vitalimport. Migratie0162 lokaal toegepast. 35 gerichte tests, systeemcheck, migratiecheck en synthetische mobiele/desktopcontrole (390/1440 px) slagen. Echte gegevens moeten na atleetkoppeling worden gecontroleerd.

- 18 november — mySASY-koppeling gebouwd: per-atleet coachschakelaar/status, individuele toestemming, eenmalige sessiegebonden GET-callback en afzonderlijke accountbevestiging, meetoverzicht van 30 dagen, verzoekgestuurd verversen, gedeelde 1000-verzoekenlimiet en coachleesweergave met vitals-deelrechten. Migratie 0161 lokaal toegepast. 32 gerichte tests en systeem-/migratiecheck slagen; synthetische Chrome-controle op 390/1440 px uitgevoerd. Render vereist nog `MYSASY_CLIENT_SECRET`; app-ID is standaard31. Echte autorisatie/API nog niet getest. Geen automatische synchronisatie, Daily-vitalmapping of training-profile-endpoint in deze eerste versie. Drie bestaande Oura-testfouten door stringdatums in de ongewijzigde activity-eventhandler zijn apart vastgesteld; zie DEVELOPMENT.

- Klokknop voor gemeten Main-reps verschijnt nu ook bij Garmin E in Athlete Diary en Individual Plans. De brondata werden al opgeslagen; alleen de templatevoorwaarden sloten E nog uit. De gedeelde Diary-partial dekt desktop en mobiel.

## 18 november 2026 - Combine bewaart gecontroleerde Main

- Garmin E Combine neemt de reeds gecontroleerde Main-velden en meetloads volledig over en voert geen tweede indelingscontrole of AI-analyse uit. Alleen lapreferenties schuiven op; ook ignored_laps en expliciete lapzones verschuiven mee. Opnieuw combineren vervangt een eerdere mislukte combinatiecache met de actuele gecontroleerde onderdelen. Niet-gecontroleerde Main blijft expliciete analyse vereisen.

- Garmin E: instructie voor rep–pauze-alternatie aangescherpt, met structuur vóór zones en continue autolaps als tegenvoorbeeld. Validator wijst hoge herstelzones niet meer uitsluitend op hun label af; gemeten >=20%-werksnelheidscontrast blijft vereist. Synthetische regressie met progressieve Z1–Z4-werkreps en Z3-herstel blijft één reeks; te snelle pauze wordt afgewezen. 39 Garmin E-tests en Django check slagen. Live herkenningsverbetering nog te beoordelen.

## 17 november 2026 - Automatische COROS FIT-import

- Render controleert gekoppelde ingeschakelde accounts iedere vijftien minuten op ontbrekende bestanden in de afgelopen zeven dagen. Handmatige import blijft beschikbaar. Databaseclaims, gedeelde downloadquota, herpogingen en deduplicatie ondersteunen meerdere workers. Atleet en coach zien controle-/importtijden en veilige foutmeldingen. Migratie 0160 vereist; geen automatische Diary-mutaties.

- Watch Use AM/PM vanuit het atleetaccount zoekt bij POST nu ook de server-side Base Planning-training op, net als bij openen van het dagdeel. Daardoor wordt een bestaande training niet onterecht als leeg geweigerd. Werkelijk lege dagdelen blijven zonder Extended edit rights geblokkeerd. 25 Watch/Plan-tests en Django check slagen.

- Garmin E normaliseert laps trager dan 10:00/km en stilstand naar rust vóór de voorstelcontrole. Ook lange transfers vóór/na de training blokkeren zo geen WU/CD-voorstel meer. 38 Garmin E-tests en Django check slagen.

## 17 november 2026 - COROS-activiteiten en handmatige FIT-import

- MCP-tekst wordt gedecodeerd en als compacte activiteitkaarten getoond. Per activiteit kan de eigen atleet het originele FIT-bestand ophalen voor de bestaande horlogeanalyse. Ondertekende activiteitselectie, begrensde HTTPS-download, FIT-validatie, deduplicatie en toestemming na netwerk-I/O worden gecontroleerd. Geen Diary-mutaties bij import. 42 gerichte tests plus Django/migratiecontrole slagen. OAuth en activiteitenpreview eerder live bevestigd; originele FIT-download nog live te testen.

- COROS-tegelcorrectie: de actieve `/planning/?section=hardware`-route geeft nu ook de coachtoestemming door aan de Hardware-template. Daardoor verschijnt de tegel voor ingeschakelde atleten; eerder was alleen de oudere dashboardroute aangevuld.

- COROS MCP heeft nu een coach-only toestemmingsschakelaar per atleet in Connections, standaard uit, plus de verbindingsstatus. Uitschakelen verwijdert de lokale tokens en blokkeert direct de MCP-routes. Migratie 0159 vereist.

## 17 november 2026 - Eerste COROS MCP-koppeling

- Hardware biedt eigen atleten COROS account: EU OAuth met dynamische clientregistratie, PKCE, veilige callback, tokenvernieuwing en ontkoppelen. Read-only testvenster haalt recente activiteiten op via MCP; geen automatische Diary-mutaties. Acht COROS-tests, Django check en migratiecontrole slagen. Live OAuth en MCP-respons nog te testen na deploy.

## 17 november 2026 - Oura-controles alleen overdag

- Automatische Oura-controles volgen de apparaattijdzone: 07:30–09:00 iedere tien minuten, daarna op hele uren 10:00–20:00. Van 21:00 tot 07:30 worden ook achterstallige controles uitgesteld tot 07:30.

- Garmin E verwerkt expliciete lapzonecorrecties (`lap 24 Z1`) vóór WU/CD-validatie en bewaart ze bij herhaalde voorstellen. De gebruikerzone wijzigt de zonetoewijzing, met behoud van gemeten afstand en tijd; overige laps behouden hun eigen controles.

- Garmin E speelt expliciete zonecorrecties uit de gebruikersgeschiedenis opnieuw af vóór iedere voorstelcontrole, inclusief herstelverzoeken. Daardoor blijven eerdere WU/CD-correcties behouden bij `try again` en wanneer een nieuw modelantwoord de servervelden niet bevat.

- Expliciete gebruikerscorrecties voor Alternative-WU/CD (zoals `die 1e 20' Z1`) worden nu als gebruikerszone in het gecontroleerde voorstel en de gemeten ALT-tijdtoewijzing verwerkt. Ontbrekende HR verhindert deze expliciete correctie niet; de HR-metingen zelf blijven bewaard.

- Garmin E accepteert naast expliciete zonebereiken ook een enkele gebruikerszone voor een afstandsgroep, bijvoorbeeld `4×50m sprints Z6`, en verwerkt die in de gecontroleerde preview.

- Compacte Alternative-intervallen blokkeren niet langer op een ontbrekende HR-zone van een afzonderlijk blok. Dat blok blijft zonder zonelabel, met de gemeten HR/duur behouden. Vragen in de chat behouden hun inhoudelijke antwoord in plaats van een generieke updatefout.

- Garmin E herkent compacte Alternative-verzoeken met mm:ss-notatie (zoals 6*6:00). Expliciete set-starts ondersteunen gemengde patronen met voorafgaande werkblokken. Bij een mislukte update wordt de bevestigende modeltekst vervangen door een feitelijke melding dat het gecontroleerde voorstel niet is aangepast. Validatie: 34 Garmin E-tests en Django check.

- Garmin-chat scrollt na opbouwen van het antwoord nogmaals na browserlayout naar het laatste bericht. De eerdere scroll gebeurde terwijl het nieuwe chatvenster nog los van de pagina stond en had daardoor geen effect.

- Aanvulling op Garmin-CD-fix: de aparte Diary-opslagroute behield alleen Main-laps. Deze bewaart nu ook ongewijzigde gemeten WU/CD/Sprint-laps, zodat een nieuwe CD niet de bestaande warming-upmeting verwijdert.

## 16 november 2026 - Handmatige CD blijft aanvulling op Garmin-meting

- Een gewone Save na Garmin E zette het slot onbedoeld terug naar Planned en verwijderde de gemeten loads. Daardoor maakte `1000 m CD` van een gemeten sessie van 7,0 km een tekstberekening van 5,7 km. De Save behoudt nu bron en meting; Diary en Stats tellen alleen het nieuwe CD-type aanvullend mee. De regressie geeft 7,0 km gemeten plus 1,0 km Z1-CD = 8,0 km, zonder de gemeten Main opnieuw te berekenen.

## 16 november 2026 - Eerste lactaatvelden in Athlete Input

- Onder HR bij Z2 en Z3 kan de trainer nu per atleet vrije tekst voor respectievelijk LT1 en LT2 bewaren. Dit is de eerste invoerstap; de waarden sturen nog geen zones of berekeningen aan.

## 16 november 2026 - Standard Strength veilig verwijderen en archiveren

- Permanente verwijdering heeft nu een aparte waarschuwing en is uitsluitend mogelijk voor nooit gebruikte schema’s. Eerste gebruik wordt blijvend gemarkeerd. Gebruikte schema’s bieden alleen Archive; het archief bewaart koppelingen, verbergt nieuwe keuzes en ondersteunt Restore. Migratie `0156_archive_standard_strength_programs` vult de gebruiksstatus voor bestaande gekoppelde schema’s.

## 15 november 2026 - ALT-minuten hebben dezelfde Stats-bediening als loopkilometers

- `ALT total min` en ALT Z1–Z6 zijn afzonderlijk aan/uit te zetten. Gekozen ALT-zones stapelen in één minutenstaaf; ALT total staat desgewenst als aparte staaf ernaast. De hovertekst toont het gekozen ALT-zonetotaal plus iedere gekozen zone, gelijk aan de kilometerbediening.

## 15 november 2026 - Progressieve Watch-kleur blijft zichtbaar bij meettekst

- Een Watch-segment waarvan de kalendertekst door gemeten tijd/tempo wordt vervangen, gebruikt voor de pill-kleur nu nog steeds het opgeslagen bronbereik. Daardoor krijgt bijvoorbeeld `1300 m Z2>Z4` de Z2/Z3/Z4-verloopkleur, ook wanneer het label zelf `1300m - 5:33 - 4:20/km` toont.

## 15 november 2026 - Garmin E bewaart expliciete zonebereiken in het voorstel

- Een gebruikerscorrectie zoals `6×250m Z3>Z5` of `800m Z1>Z3` wordt nu server-side uit het bericht gelezen en aan exact één overeenkomende gemeten werkgroep gekoppeld. De Checked E preview toont daardoor werkelijk het gevraagde bereik; alleen een bevestigende modelzin is niet meer voldoende. De bronlaps, gemeten lapzones en zonetotalen blijven ongewijzigd.

- Stats kan naast loopkilometers en ACWR nu een afzonderlijke, per ALT-zone gestapelde minutenstaaf tonen. De km-, ALT-minuten- en ACWR-assen verschijnen alleen wanneer hun onderwerp actief is en worden dynamisch links/rechts geplaatst (bij alle drie: km links-buiten, ALT links-binnen, ACWR rechts).

## 15 november 2026 - Selecteerbare weektotalen en ACWR in Stats

- De individuele Stats-grafiek toont selecteerbare staven voor Total km en iedere afzonderlijke loopzone. Total km staat standaard aan; Z1–Z6 kunnen onafhankelijk worden toegevoegd of verborgen. Actieve zones worden per week gestapeld; de afzonderlijke Total-kolom staat indien actief daarnaast.
- De rechteras toont optioneel ACWR total, aerobic Z1–Z3 en anaerobic Z4–Z6 en loopt vast van 0,2 tot 2,2 in stappen van 0,2. Iedere ratio deelt de huidige week door het gemiddelde van exact de vier voorgaande kalenderweken; vier verborgen aanloopweken ondersteunen het begin van de gekozen periode. Een nulnoemer levert geen punt. Regressie met 10/20/30/40 km gevolgd door 50 km geeft 2,00 voor total, aerobic en anaerobic.
- De grafiek heeft geen gewone horizontale rasterlijnen. Zodra ACWR zichtbaar is, markeren lijnen 0,8 en 1,3. Wanneer uitsluitend ACWR-reeksen zichtbaar zijn, kleuren de bereiken onder 0,8 lichtblauw, 0,8–1,3 lichtgroen en boven 1,3 lichtrood; met km-staven blijven alleen de twee grenslijnen staan.

## 15 november 2026 - WU/CD rond Race Calendar-wedstrijd

- Handmatig opslaan in Athlete Diary bewaart WU/CD rond de vaste wedstrijd en kopieert voor Main de actuele Race Calendar-naam, afstand en status naar de persoonlijke override.
- Garmin/Watch-import bewaart de gemeten WU/Main/CD en loads en markeert het opgeslagen Main als de gekoppelde kalenderwedstrijd. Daardoor overschrijft de virtuele wedstrijd na verversen niet langer het hele dagdeel. Beide opslagroutes hebben een gerichte regressietest; gewone WU/CD-opslag blijft eveneens getest.

## 15 november 2026 - Stats volgt persoonlijke trainerplan-override

- Stats gebruikte bij een via Base Planning toegewezen trainerplan altijd de gedeelde slot, terwijl Individual Plans een aanwezige atleetspecifieke override toonde. Daardoor kon dezelfde week bijvoorbeeld 60,5 km in Stats en 34,3 km in Individual Plans tonen, met ook afwijkende zoneverdeling.
- Stats kiest nu eerst de persoonlijke slot en valt alleen zonder die override terug op de gedeelde slot. Een regressie met 34,3 km lopen plus `2×30 min bike Z1` houdt de grafiek op 34,3 km en neemt de Alternative niet als hardloopkilometers mee.
- Aanvullende productiecontrole liet zien dat gedeelde coachtoegang nog een tweede bronverschil gaf: Stats zocht het Flex-plan bij de eigenaar van de atleet, terwijl Individual Plans het Flex-plan van de actief gekozen coach gebruikt. Stats ontvangt nu expliciet die actieve coach; een regressie met verschillende atleet-/coach-eigenaren kiest 34,3 km uit het actieve Flex-plan in plaats van 60,5 km uit het onderliggende plan.
- De productiepagina bleef daarna afwijkend doordat Stats individuele Base Planning alleen als terugval gebruikte wanneer een gewone planslot ontbrak. Individual Plans laat Base Planning juist een gedeelde planslot per dagdeel vervangen. De volledige bronvolgorde is nu gelijkgetrokken en daarnaast is daggebonden persoonlijke voorrang bij overlappende plannen getest. Een gedeelde 60,5-km-slot met Base Planning van 34,3 km plus fiets-ALT levert daardoor 34,3 km.
- Omdat de live grafiek ondanks de broncorrecties ongewijzigd bleef, is voor trainers een beperkte diagnoseweergave toegevoegd via `?debug=1`. Deze toont uitsluitend de reeds toegankelijke trainingsbron, segmenten en berekende loads per dagdeel, zodat de resterende productieafwijking op feiten kan worden herleid in plaats van opnieuw te gokken.
- De productie-uitvoer bewees vervolgens dat ALT correct 0 m leverde, maar Stats uitsluitend de gedeelde MID-slots gebruikte. De ontbrekende persoonlijke week stond in een trainerplan; Stats sloot alle trainerplannen vooraf uit als directe kandidaat, terwijl Individual Plans een persoonlijke dagslot daarin juist voorrang geeft. Trainerplannen worden nu meegenomen wanneer ze de atleet targeten of een persoonlijke override bevatten; gedeelde slots blijven ondergeschikt aan Base Planning.
- Omdat de persoonlijke slots na die correctie nog niet in de geselecteerde productiebron verschenen, toont `?debug=1` aanvullend alle persoonlijke TrainingSlot-records van de atleet uit de laatste twee weken, met plan-ID, plannaam, eigenaar-ID, segmenten en berekende loopmeters. Dit maakt zichtbaar in welk plan de door Individual Plans getoonde week werkelijk is opgeslagen.
- De inventaris vond de juiste week in `Flex Planner 3` (#41, eigenaar 3), buiten de op de actieve coach gefilterde Stats-plannenlijst. Stats ontdekt Flex-plannen nu rechtstreeks via persoonlijke slots van de toegankelijke atleet binnen de gevraagde datums. Bij meerdere Flex-plannen krijgt de actieve coach voorrang, daarna de eigenaar van de atleet. De regressie geeft een buiten de meegegeven plannenlijst opgeslagen persoonlijke 34,3-km-week voorrang op een zichtbare gedeelde 60,5-km-week; fiets-ALT blijft 0 km.

## 15 november 2026 - Garmin E kiest tijd bij gelijke hele-minuutreps

- In een opname met acht werkreps van exact 3:00 en wisselende afstanden van circa 750-800 m koos E aanvankelijk afstandsreps; pas na de aanwijzing `8×3'` werd de bedoelde tijdstructuur herkend.
- E corrigeert zo'n modelvoorstel nu lokaal vóór de gewone meetvalidatie naar tijdreps. De exacte regressie levert `8×3' Z2 p75`; laptoewijzing en alle gemeten waarden blijven intact.

## 15 november 2026 - Athlete Diary-weekrand niet meer afgesneden

- De op 10 november toegevoegde vaste desktophoogte van het kalenderpaneel kapte een volgende weekrij aan de onderrand af en liet daaronder ongebruikte paginaruimte staan. De eigen verticale tabelscroll is verwijderd; de kalender groeit weer natuurlijk mee met volledige weekrijen.
- Previous week/Today/Next week scrollen de gewone pagina naar de gekozen week en behouden de horizontale positie. Mobiele dag-/weekweergave is ongewijzigd.

## 15 november 2026 - Garmin E behoudt gemengde paren voor slotreps

- Na de correcte laptoewijzing formatteerde E de zeven werkreps als `1750 // 850 // 1750 // 4×850`. Daarmee werd de 850 van het tweede 1750/850-paar visueel bij het slotblok getrokken.
- De formatter herkent nu op de al gevalideerde doelreeks een herhaald gemengd voorblok met een homogeen restant. Dezelfde reps verschijnen als `2×(1750-850) // 3×850`; metingen, volgorde, zones, herstel en totalen veranderen niet.

## 15 november 2026 - Garmin E kan expliciete overgangslaps negeren

- In de 31-lapscasus bleef E laps 4-16 als recovery aanbieden, ook nadat de gebruiker vroeg ze te negeren. Lap 5 is vrijwel even snel als een naburige werkrep en werd daarom terecht steeds afgewezen met `Lap 5 is not clearly slower than its neighboring work reps`.
- Het E-schema en de validator hebben nu `ignored_laps`. Expliciet genegeerde laps blijven zichtbaar en als bronmeting bewaard, maar tellen niet mee in WU/Main/CD, werkreps of trainingstotalen. De exacte regressie accepteert laps 1-3 als 3000 m WU, negeert 4-16, gebruikt 17/19/21/23/25/27/29 als werk en 31 als CD.

## 15 november 2026 - Garmin E herstelt van servicetime-out

- Lange E-gesprekken met 31 laps konden herhaald na circa twintig seconden eindigen met de algemene melding dat het bericht niet kon worden afgerond. E gebruikt nu low reasoning, een eerste limiet van 16s en bij een service-/netwerktime-out één beknopte tweede poging van maximaal 8s binnen circa 26s totaal.
- Een time-out-herstart telt als de ene herstelpoging; er volgt daarna geen derde modelaanroep. Als ook de tweede poging afbreekt, benoemt de popup voortaan expliciet dat het antwoord niet op tijd kwam en blijven gesprek en gecontroleerd voorstel behouden.

## 15 november 2026 - Garmin E behoudt werkreps bij WU-correctie

- Een modelantwoord dat alleen laps 1-3 als 3000 m WU terugstuurde werd afgewezen met `Supply the measured work repetitions`, hoewel de gemeten preview de resterende werkblokken al bevatte. E completeert zo'n grenscorrectie nu vanuit de server-eigen metingen en valideert vervolgens opnieuw alle bronlaps.
- Regressie met de 31 getoonde laps bewaart laps 1-3 samen als 3000 m WU, houdt lap 4 buiten de WU, neemt de korte snelle laps afzonderlijk als gemeten Main-reps op en behoudt de latere 1700/850/1750/850/800/850/800/3000 m-blokken. Er wordt geen nieuw setpatroon gegokt.

## 15 november 2026 - Atleet beheert eigen whereabouts

- Atleten met ingeschakelde Year Planner Whereabouts-toegang kunnen hun eigen gewone whereabouts in de Year Planner toevoegen, wijzigen en verwijderen. Periodisering blijft alleen-lezen en server-side mutaties blijven strikt beperkt tot de eigen atleet.
- Camp is voor atleten uitgesloten van de Year Planner-editor. Bestaande Camp-ranges blijven zichtbaar maar kunnen daar niet worden geopend, versleept, vergroot/verkleind of verwijderd; kampgegevens worden uitsluitend via de Camps-tegel gewijzigd.

## 14 november 2026 - Eén Alternative-lap direct bruikbaar in E

- Een beschrijvend modelantwoord zonder laptoewijzing kon zelfs één volledige Alternative-lap blokkeren. E valideert die ene bronlap nu bij openen rechtstreeks, na de bestaande toegangs- en toestemmingscontroles. Ook een eerder vastgelopen gesprek krijgt zo een bruikbare preview; bestaande gecontroleerde resultaten worden niet vervangen.
- Voorbeeldregressie: 3603s, gemiddelde lap-HR 146 en eind-HR 160 levert bij passende persoonlijke grenzen `Elliptical 60' Z1`. Use slaat 3603s op, inclusief originele HR en gemeten zonetotalen; gewijzigde tekst met hetzelfde token wordt geweigerd. Zonder bruikbare HR blijft de exacte duur zonder zone beschikbaar. E behoudt eind-HR + persoonlijke correctie; C/D zijn niet gewijzigd.
- Validatie: 87 gerichte E/C/D/Alternative-tests, drie JavaScript-controles en `manage.py check` geslaagd, inclusief directe vrijgave zonder AI-call, opslag, handtekeningcontrole, herstel van een oud gesprek en ontbrekende HR. Geen UI-wijziging; live Render-uitkomst nog niet bevestigd.

## 14 november 2026 — Eerste E-analyse direct bruikbaar, gesprek optioneel

- Bij nieuwe opnames start de browser automatisch achtereenvolgens de E-analyse. De eerste reactie moet bij voldoende meetbewijs een volledige laptoewijzing bevatten. Een uitsluitend beschrijvend antwoord wordt binnen het bestaande budget één keer aangevuld, zonder dat de gebruiker eerst om een voorstel moet vragen.
- Na meetcontrole worden Use/Add actief en klapt de chat in als er geen ongestuurd conceptbericht staat. De analyseknop kan zonder chattekst opnieuw proberen. Interne analyseopdrachten blijven uit de zichtbare gebruikersgeschiedenis; de gewone gesprekscontext blijft beschikbaar voor het model.
- De browser voegt asynchrone antwoorden samen met de actuele lijst, bewaart concepten en Combine-selecties en voorkomt dat een volgend antwoord een eerder resultaat overschrijft. Combine wacht op lopende analyses.
- Tests controleren direct bruikbare eerste resultaten, herstel van een eerste antwoord zonder voorstel, hergebruik van resultaat zonder extra AI-call, automatische analyse van twee opnames, behoud van beide previews, conceptteksten en selecties. Modelantwoorden zijn gemockt; de meetcontroles blijven ongewijzigd.

## 14 november 2026 — Combine beschikbaar in Garmin E

- De E-versie miste de C/D-combinebediening. E heeft nu dezelfde selectie van twee of drie loopopnames met WU/Main/CD-rollen. Samenstellen gebeurt op de server, op basis van de originele toegankelijke opnames; de browser levert geen trainingsmetingen aan.
- Een al gecontroleerde E-Main wordt waar mogelijk hergebruikt en met de buitenopnames opnieuw gevalideerd. Zonder gecontroleerde Main kun je eerst combineren en daarna de hele combinatie analyseren/bespreken. De combinatie heeft een eigen gesprek en blijft gekoppeld aan de bronopnames via een ondertekende verwijzing.
- Tests controleren combineren vóór/na analyse, bronbehoud, beide klokreps, Use-opslag, ongeldige rollen/bronnen, gewijzigde tokens en het doorgeven van de combinatie aan vervolggesprekken. C/D's bestaande clientcombinatie blijft intact; Alternative valt buiten WU/Main/CD-combineren.

## 14 november 2026 — Kleuren van herhaalde tijd-/zoneparen

- De tijdnotatie werd correct opgeslagen, maar de kleurlogica herkende alleen afstandsonderdelen. In de Diary zat bovendien een oudere, losse kleurfunctie. Een direct geschreven `z2-3'` kon onterecht als progressie naar Z3 worden gelezen.
- De gedeelde kleurfunctie leest nu minuten, seconden, decimalen en minuten-met-seconden in samengestelde reps. De Diary gebruikt dezelfde functie als de planners en past deze opnieuw toe na een HTMX-celupdate. `10' Z2 - 5' Z1` krijgt 66,667% roze gevolgd door 33,333% licht; `5' z2-3' z1` krijgt 62,5% en 37,5%.
- Gerichte JavaScript-regressies behouden de bestaande afstands-/T-/zoneprogressies en controleren beide getoonde tijdvoorbeelden, minuten/secondencombinaties en zonevolgorde. Dit wijzigt alleen de weergave; trainingstekst, bronmetingen en totalen blijven gelijk.

## 14 november 2026 — Compact Alternative-voorstel daadwerkelijk opslaan

- De eerdere reparatie vroeg wel een volledige laptoewijzing op, maar de Alternative-formatter maakte daar altijd opnieuw losse meetblokken van. Een afgesproken compacte notatie kon daardoor nog steeds niet verschijnen.
- E heeft nu een gecontroleerde compacte presentatie (`format:compact` plus nominale tijd-/zonekeuzes). Herhaalde tijd-/zoneparen worden samengevoegd; in de numerieke ellipticallaptest wordt het voorstel `15' Z1 // 4×(10' Z2 - 5' Z1) // 6'28 Z2` en komt diezelfde vorm via Use/Add in de Diary.
- Brondata staat apart per ALT-segment (migratie `0154`). De test controleert zowel 4.888 nominale tekstseconden als de oorspronkelijke 4.955 gemeten seconden, met ongewijzigde werkelijke HR-verdeling van 2.764s Z1 en 2.191s Z2. Add behoudt een bestaande looptraining. Niet-onderbouwde zones of onpassende nominale tijden worden afgewezen.
- De parser ondersteunt gemengde tijd/zoneparen en `6'28`. Gewone Alternative-progressies en herhalingen zijn opnieuw getest. Handmatige tekstwijziging verbreekt de binding met eerdere meetgegevens.

## 14 november 2026 — E-correcties daadwerkelijk naar de preview

- Het model kon na een correctie in vrije tekst instemmen met een AM-voorstel maar `proposal:null` teruggeven. De onderliggende preview bleef daardoor op de eerdere geldige versie staan.
- De E-opdracht onderscheidt nu bespreken en wijzigen. Bij een expliciet gebruik-/voorstelverzoek zonder laptoewijzing wordt binnen het bestaande aanvraagbudget één herstelvraag gedaan. De aangepaste, volledige indeling wordt opnieuw tegen de originele metingen gecontroleerd; een tweede reparatie in dezelfde aanvraag wordt niet gestart.
- Previewstatus en antwoord melden nu expliciet wanneer de bruikbare versie niet veranderde. Het Alternative-regressievoorbeeld corrigeert de laatste 6:28 van CD naar werk, simuleert eerst een uitsluitend tekstuele bevestiging en controleert daarna de nieuwe preview, ondertekend Use/Add, totale duur en behoud van looptraining bij Add.

## 14 november 2026 — Garmin E praat ook over Alternative

- De E-chat was aanvankelijk uitsluitend beschikbaar bij Main/looptraining. Alternative had geen chat en uitgeschakelde opslagknoppen. E ondersteunt nu ook tijd-/HR-opnames zonder loopafstand.
- De numerieke Alternative-laps en sportnaam worden aan dezelfde vrije gespreksroute aangeboden, met een aparte tijdvalidator. Iedere bronlap moet worden toegewezen. De uiteindelijke Alternative bevat alle gemeten WU-, werk-, herstel- en CD-tijden, met HR-zones plus de persoonlijke correctie. Geen verzonnen snelheid of loopkilometers.
- Use/Add gebruikt dezelfde ondertekende opslagcontrole; Add Alternative laat bestaande looponderdelen intact. Tests met de tien ellipticallaps (15:30, vier circa tienminutenblokken met circa vijf minuten herstel en 6:28 slotblok) controleren volledige tijdsduur, zones, chat, opslaan, manipulatieafwijzing en behoud van de looptraining. De gerenderde chat wordt voor zowel loop- als Alternative-kaarten getest.

## 14 november 2026 — Opslag E na browser-JSON

- Een live E-preview kon correct zijn maar bij Use/Add worden afgewezen: JavaScript stuurt gehele getallen zonder `.0` terug, terwijl de ondertekende controle de oorspronkelijke Python-JSON-spelling vergeleek. De regressietest reproduceerde HTTP 400 met een ongewijzigde, door de browser herschreven payload.
- De controle normaliseert nu alleen werkelijk gelijke gehele getallen, ook in geneste HR-meetpunten. Fractionele metingen worden niet afgerond; gewijzigde waarden blijven ongeldig. E toont bij opslagfouten de korte, leesbare servermelding in plaats van altijd de algemene dagdeelmelding. Bestaande E-gesprekken kunnen opnieuw worden geopend voor een verse opslagbevestiging.

## 14 november 2026 — Garmin E: vrij gesprek met gecontroleerde training

- Opt-in E heeft nu een eigen knop, endpoint, gespreksprompt en validator. De chat kan observeren, uitleggen en vragen stellen zonder steeds trainingsvelden te veranderen. Aanvragen gebruiken de volledige numerieke lapvolgorde en server-eigen gesprekscontext, zonder naam/GPS/tokens. E kan per gesprek wisselen tussen snelheid, HR en auto.
- Alleen complete, gemeten laptoewijzingen worden bruikbare previews. Use/Add heeft een extra ondertekende opslagcontrole; bron `watch_e` ondersteunt dag-/weektotalen, klokreps en Watch/Plan. Alternatieve trainingen blijven intact bij Add running.
- Gesprekken staan in `GarminEConversation`, per gebruiker/atleet/opname/bronfingerprint, met een database-lock tegen gelijktijdige antwoorden. Opnames met onvolledige lapdata worden niet door E gereconstrueerd. Niet-hardloopanalyse en combineren van losse opnames blijven buiten deze eerste E-versie.
- Migraties: `0152` voor de bronkeuze en `0153` voor gesprekken. Modelinstelling: `GARMIN_E_MODEL`, standaard bestaande `gpt-5.4-mini` met low reasoning.
- Tests gebruiken gemockte modelantwoorden: gemengde en progressieve sets, 2×8×500m, bronbehoud/klok, HR/snelheid wisselen, vragen zonder voorstel, meetafwijzingen, servicefout, bevestiging, opt-in/toestemming en ondertekend Use/Add worden gecontroleerd. Live modelkwaliteit en Render-uitrol moeten met de proefatleten worden beoordeeld.

## 14 november 2026 — Coachinstelling voor beperkte model-E-proef

- Nieuwe atleetvlag `garmin_model_e_enabled`, standaard uit; migratie `0151_athlete_garmin_model_e_enabled`.
- Coach kan via Athlete Info > General > Connections `Allow Garmin model E (experimental)` bewaren. Zelfbediening van de atleet kan de vlag niet veranderen; ongerelateerde coaches krijgen geen toegang.
- Dit is de toegangsinrichting, nog geen E-analyse/chatroute of Garmin-E-knop. Bij de implementatie daarvan moeten zowel de zichtbaarheid als iedere E-aanvraag deze vlag controleren, naast de bestaande atleettoegang en AI-toestemming. C en D blijven ongewijzigd.

## 14 november 2026 — Laatste korte rep en expliciete chathertelling

- Regressie op de numerieke 1200m + negen 200m/100m-paren met een laatste 101,52m/19s en slotrestje 19,46m/9s: C en D behouden nu alle achttien werkreps.
- De korte-repsherkenning verliest de laatste volledige werkrep niet door kort/afwezig slotherstel. Relatief traag herstel blijft geldig, ook wanneer het iets sneller dan de oude absolute 2,5m/s-grens is. De afstandsclustering telt 100m-reps onder 100m mee.
- De expliciete chatvraag `9*100m` controleert de bestaande bronreps lokaal vóór een AI-afstandscorrectie en kan de bevestigde reeks groeperen als negen 200m/100m-paren. Meters, seconden, zones, WU en alle herstelmetingen blijven intact. Alleen acht werkelijke 100m-reps blijft een afwijzing.
- C/D-endpointtests controleren de hertelling, behoud van bronloads en achttien klokreps. Aanvullende tests controleren direct stoppen, klein slotrestje, echte ontbrekende rep en te snel herstel. Geen UI-wijziging.

## 14 november 2026 — Getypte bevestiging ook vanuit eerder geopende Diary

- Een oudere, nog geopende Diary kon de bevestigingsvraag tonen maar de nieuwe bevestigingsgegevens niet meesturen. Een getypte `yes` ging daardoor opnieuw naar de gewone AI-beoordeling en kon alsnog stranden op de afstand van de langere rep.
- De server bewaart nu de laatste openstaande bevestigingsvraag in de browsersessie. `ja`/`yes` gebruikt voor dezelfde gebruiker, atleet, dag, model en activiteit de bijbehorende ondertekende bevestiging. De actuele meetgegevens en geldigheid worden opnieuw gecontroleerd; een nieuwe suggestie vervangt de oude vraag. Na bevestiging wordt deze gewist.
- Endpointregressies controleren zowel de nieuwe knoproute als losse Nederlandse/Engelse bevestigingen zonder token vanuit de pagina, inclusief een ongeldige opgeslagen bevestiging.

## 13 november 2026 — Chatbevestiging bij één langer gelopen tijdrep

- Garmin C en D vragen expliciete bevestiging wanneer een opgegeven tijdreeks volledig zichtbaar is maar één werkrep beperkt langer duurde. Voorbeeld: 6×6′ met één gemeten 6:45.
- Bevestigen via knop of `ja` verandert alleen de trainingsnotatie/preview; Use/Add slaat later op. Alle bronmetingen blijven behouden, inclusief de 6:45 in het klokje. Geen ruimere automatische herkenning of algemene afzwakking van de meetcontroles.
- Gerichte endpointtests voor beide modellen controleren vraag, bevestiging, ongeldige/verlopen token en behoud van alle zes klokreps. Afwijsgevallen en de twee bevestigingsroutes in de chat hebben afzonderlijke regressietests.

## 12 november 2026 — Simple Athlete Diary voor staf

- Staf kan bovenaan Athlete Diary `Simple` inschakelen; standaard staat deze weergave uit.
- Per AM/PM-sessie blijven het hardloop-kmtotaal, de grotere hardloop-kmtotalen per zone, Alternative-totalen en de evaluatie zichtbaar. Trainingsinhoud, whereabouts en meet-/bewerkacties verdwijnen.
- De schakelaar werkt op desktop en mobiel en kan door atleten niet worden geactiveerd.

## 12 november 2026 — Alternative-herhalingen achter activiteitnaam

- Alternative-totalen herkennen `*`, `x` en `×` nu ook wanneer een activiteitnaam vóór de herhaling staat.
- `Elliptical 16×3' p45 Z2>Z3` telt direct als 48 actieve minuten en verdeelt die als 24 minuten Z2 en 24 minuten Z3.
- De opnieuw berekende tekst is leidend boven verouderde opgeslagen duurmetadata; tijdelijk omzetten naar `*` is niet meer nodig.

## 12 november 2026 — Instelbare HR-correctie voor Alternative

- Athlete Info > Training defaults bevat voor coach en atleet `Alternative HR correction (Alternative → Running)`.
- De persoonlijke waarde staat standaard op +10 bpm en accepteert alleen gehele waarden vanaf 0.
- Garmin C en D gebruiken de opgeslagen waarde bij de zonebepaling en tonen dezelfde correctie in hun toelichting.
- Bij herkende tijdsintervallen wordt de correctie per werkblok toegepast op de eind-HR (lapgemiddelde als terugval). De laagste en hoogste werkzone vormen één zone of een bereik zoals `Z2>Z3`; warming-up, herstel en cooling-down bepalen de intervalzone niet.
- Migratie `0150_athlete_alternative_hr_correction` voegt de atleetinstelling toe.

## 12 november 2026 — Compactere Year Planner-layout en editor

- `Selection` staat standaard ingeklapt. Bij precies één keuze toont de samenvatting direct de naam; bij meerdere keuzes blijven de aantallen zichtbaar.
- De geopende selectie gebruikt compacte tabs met tellers voor Athletes, Basis en Coaches; per keer is alleen het gekozen selectievak zichtbaar.
- View, Layout en de zichtbaarheidsschakelaars passen direct toe; de losse `OK`-knop is verwijderd.
- De whereabouts-editor verschijnt alleen bij een gekozen cel/range, blijft tijdens bewerken boven de kalender zichtbaar en noemt de actieve atleet/coach/Basis-rij. De actieve rij en gekozen datums krijgen een subtiele markering.
- De editor gebruikt `Apply to all selected` en `Save`. Minder kaders, witruimte en een compacte selectie brengen de kalender eerder in beeld.

## 12 november 2026 — Whereabouts verplaatsen of kopiëren

- Gewoon slepen verplaatst een whereabouts-range, ook tussen atleten, coachrijen en Basis-rijen; het bestaande databaseobject verhuist zonder achterblijvende kopie.
- `Ctrl`+slepen behoudt het kopieergedrag. Een aanwijzerlabel toont tijdens het slepen `Move` of `+ Copy`.
- De server controleert de bron- en doelrij afzonderlijk voordat een verplaatsing wordt opgeslagen.

## 12 november 2026 — Other als whereabouts-categorie

- Year Planner biedt `Other` als aanvullende whereabouts-categorie in invoer en legenda.
- Other gebruikt de eigen, nog niet gebruikte donker leigrijs/blauwe kleur `#34495e`; dezelfde kleur wordt gebruikt voor de dagmarkering in Athlete Diary.

## 12 november 2026 — Oura-tegel op Hardware hersteld

- De persoonlijke pagina `More > Hardware` toont de Oura-tegel weer wanneer de coach voor die atleet `Allow Oura connection` heeft ingeschakeld.
- Koppelen, annuleren en loskoppelen keren terug naar Hardware; de bestaande toestemming, eigen-atleetcontrole, testpreview en importregels blijven ongewijzigd.

## 11 november 2026 — Garmin Health-ontvanger

- Een aparte beveiligde Push-route ontvangt Garmin Dailies, HRV Summary en Sleeps en koppelt deze uitsluitend via de bestaande Garmin user-ID aan een actief verbonden atleetaccount.
- Sleep length, Sleep quality, Morning HR en HRV vullen alleen lege Daily-vitalvelden; bestaande handmatige, Oura- en Garmin-waarden blijven behouden. Payloads zijn begrensd en ruwe gezondheidsdata worden niet opgeslagen of gelogd.
- Productbeheer ziet op `/coach/garmin/` de afzonderlijke Health-ontvangst-URL en de drie te configureren feeds. Na Render-uitrol moeten deze feeds nog in Garmin Endpoint Configuration worden ingesteld en bestaande gebruikers mogelijk opnieuw toestemming geven.

## 10 november 2026 — Gemeten-repsklokje in Individual Planner

- Polar/Garmin-trainingen tonen in Individual Planner nu hetzelfde klokje als in Athlete Diary.
- De popup gebruikt de reeds opgeslagen gemeten Main-reps/splits en toont afstand, tijd, tempo en beschikbare hartslagwaarden.
- Het klokje is een eigen actie en opent niet tegelijk het trainingsformulier; geplande trainingen krijgen geen klokje.

## 9 november 2026 — Alternative-minuten in Z4–Z6

- Alternative telt nu minuten in alle zones Z1 tot en met Z6; voorheen werden Z4–Z6 bewust weggefilterd.
- Een invoer zoals `3x 8' z4` levert 24 minuten ALT Z4 in de sessiekop en de weektotalen van Athlete Diary.
- Flex Planner gebruikt dezelfde zoneregel. Alternative-minuten blijven los van de hardloopkilometers.

## 9 november 2026 — Optionele mobiele weekweergave

- Athlete Input > General > Athlete Diary bevat `Week view in mob diary`.
- De optie staat standaard uit en behoudt dan de compacte mobiele weergave met één dag tegelijk.
- Ingeschakeld toont de mobiele Diary alle zeven dagen onder elkaar; desktopgedrag blijft gelijk.

## 9 november 2026 — Progressieve zone binnen herhaalset

- Setnotatie accepteert nu een progressieve zone binnen de haakjes, bijvoorbeeld `2*(300m z2-200m z3>z4)`.
- De afstand van alleen het progressieve onderdeel wordt verdeeld over de genoemde zone-range; in dit voorbeeld telt 600 m als Z2, 200 m als Z3 en 200 m als Z4.
- De live herberekening van de Flex Planner en de meerkleurige trainingspill volgen nu dezelfde verdeling; een nieuwe statistiekcacheversie voorkomt oude weektotalen na uitrol.
- Dezelfde notatie buiten haakjes en bestaande samengestelde afstands- en tijdsets blijven ongewijzigd.

## 8 november 2026 — Athlete Diary-feedback en subtielere weekindeling

- Desktopfeedback staat in vaste, over alle dagen uitgelijnde rijen direct onder respectievelijk AM en PM. Daardoor blijft iedere evaluatie bij het juiste dagdeel zonder verticale verspringing door verschillende trainingshoogtes. Iedere sessie toont maximaal twee regels commentaar naast de status, met de volledige tekst in de bestaande tooltip.
- De weekendtint is teruggebracht zodat hij de actuele gele week niet meer overheerst.
- De ingeklapte Week report-samenvatting is visueel geïntegreerd met Week en Total: geen los wit knopvlak, wel een rustige scheidingslijn. Gedrag en opslag zijn ongewijzigd.

## 8 november 2026 — Athlete Diary-navigatie en Week report compacter

- De desktopkop heeft duidelijke labels voor Year, Athlete en History, plus Previous week, Today en Next week. Zones & times en Today's training blijven afzonderlijke acties met hun bestaande functies.
- Week en Total zijn smaller. Week report toont in de compacte stand het label Week report met vier kleurindicatoren; openen toont de bestaande vier tekstvelden en verbreedt de kolom tijdelijk. Maximaal één weekrapport staat tegelijk open.
- AM en PM zijn in iedere desktopdagcel expliciet gelabeld. Gewone tabelranden zijn lichter en evaluatiekaarten hebben geen afzonderlijke harde rand meer; invoervelden en statuskleuren blijven herkenbaar.
- Ingevulde Week report-bolletjes zijn groter, donker verzadigd en voorzien van een contrasterende ring; lege onderdelen zijn uniform lichtgrijs. Trainingssamenvatting en trainingsinhoud hebben een rustige vaste hiërarchie. De vier Daily vitals delen op desktop één rustige invoergroep met randloze velden en zichtbare focus.
- Sleep quality toont altijd één decimaal. Weekgrenzen zijn sterker dan gewone cellijnen, dagkoppen zijn sticky en weekenden licht gemarkeerd. Mobiel staat de weeksamenvatting boven zeven dagknoppen en wordt steeds één volledige dagkaart getoond; de actuele dag is standaard geselecteerd.
- Desktopfeedback is per dagdeel één compacte regel met status, RPE, pijnindicator en afgekorte tekst. De volledige tekst blijft via tooltip en popup beschikbaar; de mobiele evaluatiepresentatie is niet gewijzigd.
- Mobiele Diary-weergave, weekrapportopslag, rechten en trainingsinhoud zijn niet gewijzigd.

## 8 november 2026 — Race Calendar compacter en rustiger

- In de Year Planner is er tijdens Race Calendar-weergave nog maar één terugactie: de schakelknop wordt `← Year Planner` en de gewone Back-knop verdwijnt tijdelijk.
- Jaar- en periodekeuze staan op één compacte regel. Add race is standaard ingeklapt; de compacte filters passen direct toe en klappen op mobiel standaard dicht.
- Wedstrijden zijn de primaire inhoud, per maand gegroepeerd en weergegeven als lichte kaarten met een gekleurde linker statusrand. Afstanden en het totale aantal deelnemers hebben een vaste, afzonderlijke plek.
- De kalenderinhoud is gecentreerd met een maximale breedte van 1480px. Op mobiel staan filters en wedstrijdkaarten in één kolom.

## 8 november 2026 — Base planning naadloos en inklapbaar

- Het Base planning-/Ideal week-tabblad heeft geen zichtbare tweede pagina, Logout of eigen scrollbar meer. De iframehoogte volgt automatisch de inhoud en de actiebalk blijft sticky.
- Blokken zijn inklapbaar en tonen in de kop naam, periode en trainingen per week. Naam en datumbereik staan compact bij elkaar; Copy/Delete zitten onder Actions. Mobiel toont één dag per rij. Nieuwe blokkopieën heten automatisch `Block N`.
- Bestaande groepsnamen die zichtbaar met `CORE` of `CORE2` beginnen, worden in deze planner presentatief als `Strength` getoond; opgeslagen plannamen en interne typen veranderen niet.

## 8 november 2026 — General-instellingen gegroepeerd

- Athlete Input > General gebruikt op desktop twee kolommen met Basic information, Athlete Diary, Athlete permissions en Training defaults; mobiel wordt dit één kolom. Weeks visible ahead staat bij Athlete Diary en WU/CD staat compact op één regel.
- De voormalige optie `Training calendar` heet in Athlete permissions nu `Periodisation and race calendar`, passend bij de inhoud van die Year Planner-laag.
- Het blok heet nu `Planner permissions`; `Whereabouts` heet `Whereabouts calendar` en de twee schrijfrechten staan apart gegroepeerd onder `Editing`.
- Connections is inklapbaar en toont het aantal ingeschakelde opties. Automatische Oura-import staat direct onder Oura-toegang en is in de coachweergave uitgeschakeld zolang Oura-toegang uitstaat. Save/Cancel blijft als sticky actiebalk zichtbaar.

## 8 november 2026 — Zones-tab past compacter in één scherm

- Verticale marges en padding rond de kop, tabs, zones, tijdsgroepen, formaatinfo en Save/Cancel zijn verkleind zonder de invoervelden zelf te verkleinen. Het interne `Athlete ID` onder het formulier is verwijderd.

## 8 november 2026 — atletieklogische Current times-groepen

- T6 (600 m) staat nu bij Middle Distance in plaats van Sprint. De brede layout loopt van een smal Sprint-blok naar een breed Middle Distance-blok en vervolgens van Long Distance naar Road; Sprint en Road staan niet meer naast elkaar.

## 8 november 2026 — compactere Current times-verdeling

- De lege hoogte uit Current times is verwijderd: Sprint en Road delen de bovenste rij, Middle Distance en Long Distance staan als brede rijen met drie kaarten. Binnenkaarten zijn teruggebracht tot lichte scheidingslijnen.
- De vaste-formaattekst is ingeklapt onder `Time formats`; `Fill missing times` is een rustige linkactie. Op smallere schermen blijven alle vier groepen onder elkaar staan.

## 8 november 2026 — gegroepeerde tijden en sticky Athlete Input-tabs

- Current times is gegroepeerd in Sprint, Middle Distance, Long Distance en Road. `Doel` heet nu consequent `Goal`; PR/Goal-rijen hebben vaste uitlijning en lege tijdsdelen zijn visueel rustiger dan ingevulde waarden.
- De Athlete Input-tabs blijven tijdens scrollen bovenaan zichtbaar en breken op mobiel af. Opslagvelden, tijdformaten, rechten en autosave van doelen zijn niet gewijzigd.

## 7 november 2026 — compactere Athlete Input-kop en zones

- Athlete Input toont voor trainers de alfabetische atleetselector naast de titel en de acties rechts in dezelfde kop. De opslagmelding is klein en verdwijnt automatisch; persoonlijke atleteninstellingen behouden bewust geen selector.
- Z1-Z5 zijn herkenbare zonekaarten. De HR-notatie-uitleg staat één keer boven de kaarten en de snelheidsvolgordewaarschuwing verschijnt alleen na ongeldige invoer. De kop en kaarten breken op mobiel af zonder horizontaal scrollen.

## 7 november 2026 — afstandsgewogen kleuren voor samengestelde pills

- Flex Planner, Athlete Diary en Trainer Planning kleuren samengestelde Main-herhalingen met een zone per onderdeel nu in de oorspronkelijke volgorde en naar de afstand van ieder onderdeel. `16*(400m z1-100m z3)` wordt daardoor 80% Z1 en 20% Z3 in plaats van een onjuiste enkele of gelijk verdeelde kleur.
- De gerichte JavaScript-test bevat zes kleurgevallen en slaagt. `manage.py check` slaagt. De brede `PlanningOverviewTests` heeft vijf reeds bestaande, ongerelateerde fouten door verouderde namen en redirects op de Mila Planner-hoofdpagina.

## Laatste overdracht — 5 november 2026

- Laatste codecommit `42c8470` staat op main: AI-opdracht voor samengestelde kilometerreps verduidelijkt; generieke validatiedrempel blijft bestaan als minimaal 20% hogere werksnelheid dan herstelsnelheid aan beide kanten. Geen nieuwe lokale 4x3000-patroonregel, geen wijziging van model of confidencegrenzen.
- Actuele casus: AYC-atleet 70, vier blokken van drie kilometerlaps met jogpauzes. Met een passend gemockt AI-antwoord geeft C/D `4×3000 m Z2 p119`, vier klokreps 593/586/592/589s en behoud van alle bronmeters. Confidence 0.68 blijft review-only. 111 gerichte tests en manage.py check slagen; volledige core-suite niet uitgevoerd.
- Eerdere commits `bec1d8a`, `a8447c2`, `0a651fc`: niet-hardloopactiviteiten naar alleen Alternative (HR +10); gewone horlogeimport beschermt Mob/Tech, Sprint en Strength; evaluatie opent per dagdeel met training erboven. Zie START_HERE.md voor de overdracht en de secties onderaan dit document voor validatie.
- Open: Render-rollout van `42c8470` en het echte AI-antwoord voor de casus controleren. Een gemockte AI-response is geen bevestiging van live modelkwaliteit. Bij onvoldoende confidence hoort een volledig gevalideerd voorstel alleen als expliciete reviewkeuze beschikbaar te zijn.

## Privacyverklaring

- Een openbare Engelstalige privacyverklaring staat op `/privacy/` en is bereikbaar vanaf de loginpagina. De tekst omvat MiLa-verwerking, Oura en Garmin, de afzonderlijke optionele Garmin-AI-toestemming, OpenAI als verwerker en intrekking via dashboard of Athlete settings. Bijgewerkt op 31 oktober 2026; automatische Garmin-import wordt niet als bestaande functie voorgesteld. Controleer de verklaring opnieuw wanneer dataverwerking, providers of bewaartermijnen veranderen.
- De bijbehorende Engelstalige Terms of Service staat openbaar op `/terms/` en is eveneens gelinkt vanaf de loginpagina.
- Op het atleten-dashboard staat een `Hardware settings`-blok voor de optionele Oura OAuth-verbinding, alleen zichtbaar als de coach per atleet `Allow Oura connection` inschakelt. De Oura-testpagina is een tijdelijke preview; coaches kunnen die openen voor eigen aangesloten atleten. In de AYC kan de atleet met `Use Oura data` maximaal veertien dagen bekijken, individuele dagen verwijderen en de overige waarden met `Use all` opslaan. Alleen lege velden voor slaapuren, slaapkwaliteit (Oura-score / 10), Morning HR (laagste slaap-HR, afgerond op bpm) en HRV worden gevuld. Readiness is een verborgen voorwaarde. Uitschakelen verwijdert de opgeslagen Oura-koppeling. De productieconfiguratie gebruikt `OURA_CLIENT_ID` en `OURA_CLIENT_SECRET`; callback: `https://mila-trainingsplanner.onrender.com/integrations/oura/callback/`.
- Polar-toegang is per atleet standaard uit. De coachschakelaar `Allow Polar access` bepaalt of de atleet Polar-functies ziet en Polar-data-endpoints kan gebruiken; coachtoegang blijft werken.

Bijgewerkt: 5 november 2026.

## Productiestatus

- Productiebranch: `main`; pushes deployen automatisch op Render.
- MiLa is de planner voor trainers en atleten. PAC is een aparte Render-service en repository voor Match Overview en de PR-database.
- Het MiLa-logo wordt als browser- en beginschermicoon aangeboden op iOS en Android.
- De recent aangevraagde atleetaccounts zijn rechtstreeks in productie aangemaakt en aan de bestaande coach-atleetstructuur gekoppeld. Wachtwoorden staan niet in Git of projectdocumentatie.

## Campplanning

- Coach Settings bevat als eerste instelling een opgeslagen aan/uitknop `Planning Camps`, standaard uit.
- Bij inschakeling verschijnt `Details Camps` in de Coach plannings-sectie. Genoemde Camp-whereabouts worden per kampnaam samengevoegd; het overzicht bevat atleten en toegankelijke coaches met ieder hun eigen aankomst- en vertrekdatum. Per deelnemer zijn die datums en in-/uitvluchtgegevens automatisch opgeslagen; datums werken rechtstreeks de Year Planner-range bij. De campdetailtabel sorteert op alle inhoudelijke kolommen, heeft Copy/Paste en een delete-knop per bewerkbare deelnemersregel en markeert coachregels lichtgeel.
- Details Camps heeft twee afzonderlijke vervoerskolommen voor luchthaven → kamp en kamp → luchthaven, compact herkenbaar aan richtingssymbolen met volledige toegankelijke labels. Bestaande Rental Car Info wordt door migratie 0148 zonder dataverlies de heenrichting; beide richtingen doen mee met autosave, sorteren en Copy/Paste.

## Belangrijk werkend gedrag

- Garmin FIT uploads zijn beschikbaar voor coaches en geselecteerde atleten waarbij `Allow Garmin FIT uploads` is aangezet. FIT- en Garmin-zipuploads worden per atleet opgeslagen. Garmin C in de AYC leest de opgeslagen laps voor de geselecteerde atleet en hergebruikt Polar B's lapherkenning en optionele AI-structuurherkenning. Garmin C corrigeert Main-volgorde, ontbrekende herhalingen en zonebereiken aan de hand van chronologische Garmin-laps en voorkomt dubbeltelling wanneer een Main-Z1-lap ook expliciet als CD is herkend. Aangrenzende AI-segmenten met dezelfde afstand kunnen ook in een Main met andere afstanden tot één reeks worden samengevoegd wanneer het aantal werk-laps dit bevestigt; halve laps worden rechtstreeks op de ruwe afstand en volgorde samengevoegd, inclusief langere setpauzes en onafhankelijk van de tempozoneclassificatie. Dit wijzigt geen km-totalen. Opgeslagen lapsegmenten volgen de WU/Main/CD-velden. Alleen een expliciete Use AM/PM-keuze wijzigt de planning.

- In de AYC-trainingsevaluatie tonen `Polar A`, `Polar B` en `Garmin C` de resultaten van het geselecteerde model. Bestaande opgeslagen horlogeresultaten blijven zichtbaar en kunnen nog worden verwijderd. Garmin C gebruikt per atleet de lokaal opgeslagen Garmin FIT-laps van de gekozen datum; de Polar B-matcher/AI wordt hergebruikt en Garmin-bestanden van andere atleten zijn niet zichtbaar via de endpoint.
- Garmin C toont bij laps de gemiddelde hartslag en het gemiddelde van de FIT-record-hartslagmetingen in de laatste 15 seconden. De FIT-reader decodeert hartslagveld 3 en reconstrueert ontbrekende tijdstempels van gecomprimeerde records. Ontbreekt de meetreeks in een venster, dan toont de laatste-15-secondenwaarde `NA` in plaats van het lapgemiddelde; alleen de gewone gemiddelde HR kan daarop terugvallen. Laps zonder expliciete starttijd worden aan de activiteitstart en voorafgaande lapduren gekoppeld.
- De aanklikbare klokindicator bovenin een AYC-AM/PM-cel markeert overgenomen Polar A-, Polar B- of Garmin C-trainingen en toont per verwerkte Main-rep de nette geplande afstand, tijd en min/km. De gemeten afstand wordt apart bewaard en blijft de basis voor tempo; de ruwe laps en km-totalen veranderen niet.
- Model B probeert nu herhaalde afstandsblokken te herkennen, inclusief korte herstel-laps en een gecombineerde werk/pauze-lap rond de dominante herhalingsafstand. Een kort herhalingsfragment dat door een lange pauze van vergelijkbare werkblokken is afgesplitst wordt niet meer weggegooid; bij onvoldoende zekerheid blijft de Model A-uitvoer zichtbaar.
- Model B accepteert een taalmodelvoorstel alleen wanneer de voorgestelde afstanden aantoonbaar voorkomen én alle herhaalde actieve laps voor de herkende afstand zijn meegenomen; anders gebruikt het de rules-based herkenning.
- Ontbrekende tempo’s in een geldig Model B-taalmodelvoorstel worden server-side opnieuw berekend uit de gemeten laps, zodat Main-blokken altijd hun gemiddelde min/km tonen.
- Model B gebruikt optioneel een taalmodel voor complexere geneste structuren (bijvoorbeeld meerdere afstanden binnen twee herhaalde sets). Afstanden uit de AI-reactie worden server-side op 50 meter afgerond en identieke segmentreeksen worden gecomprimeerd tot sets. De vaste afstands- en tijdsberekening blijft leidend; WU en CD worden deterministisch aangevuld, ook wanneer na het laatste hoofdblok nog andere werkafstanden staan of de CD over meerdere laatste Z1-laps is verdeeld. Zonder API-sleutel of bij een ongeldige/te onzekere reactie blijft de bestaande rules-based herkenning actief.
- Vanuit een bruikbare Type A-omschrijving kunnen `Use AM` en `Use PM` WU, Main en CD naar het gekozen AYC-slot overnemen; `Continuous run` wordt niet opgeslagen als onderdeel van de trainingstekst.
- Atleten met `Extended edit rights` zien in de AYC altijd AM- en PM-evaluatievelden op zichtbare dagdelen, ook zonder training; toekomstige evaluaties kunnen dan worden opgeslagen voor verdere horloge-integratie.
- Coach Settings bevat een opgeslagen `P(ause)mode`-dropdown met `Static unless "ap"` en `Active unless "pp"`. In de eerste stand telt alleen een expliciete `ap` als Z1-afstand, in de tweede zowel `p` als `ap`; `sp` en `pp` blijven statisch. Dit geldt ook voor AM- en PM-weektotalen in Flex Planner. Bij expliciete herhalingsnotatie is het aantal uit de trainingstekst leidend boven verouderde opgeslagen herhalingsmetadata.

- Polar Type A toont voor iedere handmatige en automatische ronde naast de exacte afstand ook de afstand afgerond op 50 meter en afzonderlijke Zx- en Tx-tempoaanduidingen van de geselecteerde atleet.
- Polar Type A toont per ronde de gemiddelde HR uit de secondegegevens; deze HR is voorlopig alleen zichtbaar en heeft nog geen effect op planning of horlogedata.
- Polar Type A sluit bekende niet-hardlooprecordings, zoals fietslogs, uit met dezelfde sport-ID-regel als Type D.
- Polar Type A genereert bij duidelijke handmatige laps een beschrijving van WU, hoofdsegmenten, gemiddelde herstelduur per segment en eventuele CD.
- Polar Type A herkent ook afwisselende lange tijdsblokken met korte herstelrondes, zodat bijvoorbeeld 10' + 10' + 15' met gemiddeld 90 seconden herstel als hoofdblok wordt beschreven.
- Polar Type A valt bij één lange lap met een kleine GPS-restlap terug op een `Continuous run`-omschrijving met de totale sessieafstand en -duur.
- Polar Type A toont voor hardlooprecordings zonder handmatige laps een General description met afstand, gemiddeld tempo en bijbehorende Z-zone.

- Team Pace gebruikt goed zichtbare middengroene en warme auberginekleurige teambekleding; een teamlogo is nog niet ingesteld.
- Focus Points and Desired Improvements staat onder Planning wanneer de coachschakelaar aanstaat. Trainers kiezen een toegankelijke atleet; eigen trainers en gedelegeerde trainers met editrechten kunnen commentaar in Comment coaches, Plan en Progress per focuspunt opslaan. Commentaar wordt per coach met username-initialen en vaste coachkleur getoond. `Overwrite` staat standaard uit en geldt alleen voor dezelfde focuspunt/kolom-cel; view-only coaches kunnen alleen lezen. Edit-coaches kunnen ook de `.xlsx`-matrix met coachcomments importeren: namen worden vooraf gevalideerd en alleen niet-lege cellen vervangen de eigen comments; comments van anderen en Plan/Progress blijven staan. Prio is per focuspunt gedeeld opgeslagen als —/goud/zilver/brons; de Other 1–3-labels zijn per atleet door iedere bevoegde coach aanpasbaar. Met de Athlete setting `See desired improvement points` krijgt een atleet een beperkte eigen weergave met alleen focuspunten, prioriteit en Comments athletes; die athlete-comments zijn in het coachoverzicht zichtbaar.

- `Extended edit rights` geeft een atleet toegang tot toekomstige AYC-trainingen en lege dagdelen. `Can change base planning` staat daar los van en geeft alleen toegang tot de eigen Base Planning.
- Atleten zien in de Year Planner uitsluitend hun eigen atletenrij en whereabouts; coachrijen zijn alleen zichtbaar in de coachweergave.
- Athlete settings bevat naast `See session km` nu `See session zones`. De AYC kan per sessie een zwart `T`-getal en kleurpillen met alleen kilometers op 0,1 km tonen; de weektotalen gebruiken dezelfde `T`-notatie zonder `km`-label.
- De tab in Athlete Input heet `Zones. HR, Speed` en gebruikt binnen de tab `Current times`. De trainer kan HR-invoer en snelheidsondersteuning naast de zone-invoer beheren.
- De Flex Planner en AYC herkennen `TM` en andere T-labels alleen als losse tempo-aanduidingen. Tekst zoals `ritme` levert daardoor geen onterechte TM-kilometers meer op.

- Trainers kunnen eigen gegevens bekijken of expliciet als een toegankelijke coach kijken. Die toegang is niet transitief; view-only blijft server-side read-only.
- Atleten zien uitsluitend zichzelf in AYC, settings, races, evaluaties en, waar ingesteld, Year Planner.
- Flex Planner toont de effectieve, gepersonaliseerde planning. Het verwijderen van een flex-override onderdrukt een basistraining correct.
- Coach Settings bevat `See session km`; indien ingeschakeld tonen Flex Planner en DCO Training hetzelfde sessietotaal als AYC, met `T`-notatie zonder `km` en zonder Alternative-kilometers.
- Polar A/B- en Garmin C-trainingen bewaren de werkelijke meters en seconden uit de horlogeanalyse. Daardoor rekenen AYC, Flex Planner, DCO en weektotalen deze slots niet opnieuw om vanuit geplande zone-snelheden; de zichtbare trainingstekst toont alleen de bestaande min/km-notatie.
- Een gewone handmatige AYC-bewerking van een eerder met Polar A/B of Garmin C opgeslagen training wist de oude werkelijke lapbelasting en maakt de persoonlijke override weer een geplande training. Zo volgen km-totalen na het wijzigen van WU/Main/CD weer de ingevoerde tekst.
- Bij zo'n AYC-bewerking wordt ook een bestaand Watch-slot in het Flex Planner-plan gebruikt wanneer de kalendercel nog naar het onderliggende bronplan verwijst. Daarmee komen de gewijzigde tekst en het opnieuw berekende km-totaal niet meer in een los, onzichtbaar slot terecht.
- Ook oudere gedeelde Watch-bronslots worden bij een AYC-bewerking niet meer als actuele totalen gebruikt: er wordt dan een persoonlijke geplande override aangemaakt, zodat een extra WU/CD/Main-afstand niet tegen de oude Watch-afstand wordt verrekend.
- Bij het bewerken van een Polar A/B- of Garmin C-training vraagt een wijziging van Main eerst om bevestiging: `Are you sure? This might give an incorrect km count!`; WU, CD, Sprint en Alternative blijven zonder deze waarschuwing bewerkbaar.
- Bij zo'n wijziging van alleen WU, CD, Sprint of Alternative blijven de gemeten Main-laps en hun werkelijke tijden behouden. De aangepaste niet-Main-onderdelen worden opnieuw uit hun tekst berekend; alleen de gemeten Main-laps blijven leidend voor het horlogetotaal.
- De weergegeven werkelijke Watch-segmenten tonen repduur én min/km. Korte herstel-laps die door de horlogeanalyse in dezelfde CORE-reeks zijn geplaatst worden uit die weergave gehouden; ze blijven wel beschikbaar voor de afstandsberekening.
- Bij meerdere korte Main-reeksen in dezelfde CORE-groep worden de werkelijke tijd- en tempo-indicaties per pill gefilterd op herhalingsafstand en zone, en begrensd op het geplande aantal herhalingen. Daardoor vervuilen herstel-laps de indicatie niet en tellen 200 m- en 150 m-reeksen niet bij elkaar op. Dit verandert de km-totalen niet.
- Persoonlijke wijzigingen na de formele einddatum van een bronplanning blijven ook in Flex Planner zichtbaar, net als in AYC.
- Base Planning-koppelingen naar trainerplannen blijven ook bij meerdere geselecteerde atleten zichtbaar in Flex Planner, onafhankelijk van de formele planrange.
- Een expliciete Base Planning-koppeling kan het trainer-slot rechtstreeks laden wanneer de normale Flex-voorlaadlijst het plan mist.
- Flex Planner kiest nu per AM/PM-dagdeel het in Base Planning toegewezen trainerplan. Daarmee kan een leeg slot in een ander, alfabetisch eerder gekoppeld plan (zoals bij Brenn op 13-10 PM) de juiste training niet meer verbergen. Lege, niet-toegewezen oude persoonlijke slots tellen niet als actieve bronplanning.
- Drag/kopieer vanuit een trainerplan bewaart de Flex-override nu in het plan van de actieve coachweergave. Zo wordt een kopie vanuit een gedeeld trainerplan niet alleen in de trainingspopup getoond maar ook in de Flex Planner-cel.
- Trainer Planning kan de ingestelde periode van 1–12 weken als liggend A4 afdrukken. DCO Training kan na de atleetselectie de gekozen dag en AM/PM-slots afdrukken.
- Expliciete atleet-slots worden in Flex Planner als bronplanning herkend, ook zonder oude planlidmaatschap- of groepskoppeling.
- In Flex Planner kan een persoonlijke override met `Reset to plan` worden verwijderd, zodat de onderliggende trainertraining opnieuw zichtbaar wordt.
- AYC gebruikt dezelfde actieve bronplanning als Flex Planner; achtergebleven persoonlijke slots uit oude of niet-toegewezen plannen verbergen de actuele training niet meer.
- In AYC is individuele Base Planning nu net als in Flex leidend boven een gekoppeld groepsplan per AM/PM-dagdeel. `Rest` verbergt de groepstraining; een expliciete persoonlijke override blijft zichtbaar.
- Weekphase-kleuren komen uit Year Planner en verschijnen ook in Flex Planner, AYC en Trainer Planning. Bij meerdere fases krijgt de week een gecombineerde kleur.
- Year Planner ondersteunt één, drie of twaalf maanden, stacked of scrollend. Whereabouts zijn verplaatsbare en schaalbare datumranges met benoemde pills, diagonale overlapweergave, rij-kopiëren en bulktoepassing op de geselecteerde atleten.
- De whereabouts-dots in AYC en Flex Planner zijn beperkt tot ranges die aan die specifieke atleet zijn gekoppeld; coach- en basisplanranges lekken niet naar alle geselecteerde atleten.
- De Year Planner heeft naast de atleetselector een inklapbare coachselector. Iedere toegankelijke coach heeft een eigen whereabouts-rij; view-only coaches blijven strikt alleen-lezen.
- Trainers kunnen in de Year Planner per gekozen Trainer Planning-groep direct onder `All` een eigen `Basis - groepsnaam`-rij selecteren. Basisgegevens van verschillende groepen blijven gescheiden.
- Championships uit Race Calendar worden nu zonder deelnamefilter op alle geselecteerde Basis-rijen getoond. Meerdaagse championships lopen inclusief de einddatum; gewone races blijven per atleet en championship-dagen blokkeren Basis-periodisering ook server-side.
- Per atleet zijn Year Planner Training en Whereabouts afzonderlijk zichtbaar te maken. De atleetweergave is alleen-lezen en de legenda volgt de toegestane lagen.
- Base Planning gebruikt handmatig instelbare, aaneengesloten datumblokken. De oude onderliggende Save/Cancel-knoppen zijn verwijderd; wijzigingen blijven op de actieve tab na opslaan.
- Mobiele AYC heeft Open-knoppen, AM/PM-evaluaties, week reports, daily vitals en een popup voor niet-ingevulde evaluaties van de afgelopen zes dagen. De huidige dag en oudere trainingen tellen niet mee. De daily-vitals-popup staat buiten de AYC/team-stackingcontext, slaat mobiel zonder paginareload op en ruimt daarna de Bootstrap-backdrop en modalstatus op, zodat Safari/iOS niet in een onklikbare overlay blijft hangen.
- De desktopknoppen Previous week/Today/Next week navigeren via de gewone paginascroll en behouden de horizontale uitlijning. De kalender gebruikt geen eigen verticale scrollbar meer.
- Mobiele evaluatiecommentaren ondersteunen Nederlandse spraak-naar-tekst. Herkenningsresultaten worden per resultaatindex verwerkt om dubbele of drievoudige tekst te voorkomen.
- Evaluations ondersteunt coachvragenlijsten met gewone en matrixvragen, kopiëren vanuit eigen lijsten en van coaches met editrechten, verwijderen, inklapbare lijsten en ingevulde antwoorden per atleet. Kopiëren laat het origineel en antwoorden intact. `Active` en doelgroep zijn afzonderlijk instelbaar; iedere lijst heeft de keuze alle atleten of geselecteerde losse atleten. Titel, status en doelgroep zijn achteraf bewerkbaar; wijzigingen aan vragen zelf zijn voorlopig uitgesloten om eerder ingediende antwoorden eenduidig te houden. Het aanpassen van de doelgroep wist antwoorden niet, maar uitgesloten atleten kunnen het formulier niet opnieuw openen. De doelgroep wordt ook server-side afgedwongen. De module is per coach aan- en uit te zetten in Coach Settings en geldt dan ook voor diens atleten. Evaluation sharing kan Training-, Week- en Vitals-evaluaties per coach delen met coaches die view- of edit-toegang hebben. Zolang delen niet expliciet wordt aangezet, blijft de bestaande zichtbaarheid voor coaches met toegang behouden; na inschakelen bepaalt de matrix de zichtbaarheid per type.
- Coach Tools in MiLa bevat Track Timer voor 100–1600 m, doeltijdvisualisatie, drie-atletenmodus en tussentijden.
- Parser ondersteunt T1 en T6, progressieve Z/T-ranges met tussenliggende labels, compoundblokken en pauzenotatie `p`/`sp`.
- De Main-parser splitst ook een koppelteken tussen zelfstandige afstandsblokken (zoals `3x2000m ... - 2x1000m ...`), maar laat koppeltekens binnen samengestelde blokken tussen haakjes intact.
- Polar v3/v4-integratie en reconstructies bestaan. Polar v4-samples worden nu naast laps opgehaald en aan de tijd/afstand-matcher doorgegeven; complexe workoutmatching blijft een actief ontwikkelgebied.

## Recente onderhoudsafspraken

- Nieuwe Mila-chats starten met `AGENTS.md` en `docs/project/START_HERE.md`; `CODEX_CONTEXT.md` is alleen nog een verwijzing.
- Voor eenmalige accountimports bestaan generieke Django-management commands. Passwords en database-URLs horen nooit in Git.

## Bekende aandachtspunten

- Settings is een werkende coachdashboardtegel met onder meer Planning Camps; Stats en Polar houden hun under-development-label.
- Staff Team Overview vervangt Daily Coach Overview Other. De startpagina toont de toegankelijke atleten en de keuzes Vitals en Information Quality; elk opent het bestaande overzicht voor alle toegankelijke atleten. Info Quality toont per atleet het percentage geëvalueerde trainingen in de laatste tien kalenderdagen inclusief vandaag. De AM-sessie van vandaag telt vanaf 12:00 lokale tijd mee en de PM-sessie vanaf 21:00. Hover op het percentage toont de aantallen open en geëvalueerd; zonder trainingen staat er `NA`. Percentages zijn rood onder 60%, oranje vanaf 60%, lichtgroen vanaf 80% en donkergroen vanaf 95%; 0% is zwart met rode tekst. Vitals toont gemiddelden over de laatste veertien kalenderdagen bij minimaal drie waarden en bevat ook HR zones met Z1–Z5 per atleet; Show NA staat uit.
- In `View as coach` gebruikt Info Quality ook de Flex Planner-overrides van die actieve coach. Als trainingsevaluaties voor de trainer niet zichtbaar zijn of voor de atleet uitstaan, toont de kolom geen evaluatiegegevens zodat sessies en evaluatiestatus niet onbedoeld worden onthuld.
- Stats is bewust eenvoudig en nog in ontwikkeling.
- Polar/watch suggestions, vooral automatische workoutmatching zonder handmatige laps, hebben verdere testgevallen en verfijning nodig.
- E-mail-, WhatsApp- of pushreminders voor openstaande evaluaties zijn nog niet gebouwd; de huidige herinnering is alleen de AYC-popup.

## Laatste overdracht — 29 oktober 2026

- Ingevulde formulieren `Evaluatie seizoen 2025-2026` van Honoré Hoedt hebben Coach comment/Plan per antwoordregel: coaches kunnen bewerken, de betreffende atleet kan deze bij de eigen antwoorden lezen. Migratie `0129_evaluationresponse_coach_feedback` voegt aparte lege JSON-opslag toe zonder bestaande antwoorden te wijzigen. De productievragenlijst staat niet in de lokale database; de functie wordt begrensd op genormaliseerde coachnaam en formuliertitel. Zes gerichte evaluatietests slagen, inclusief behoud van antwoorden/indieningsdatum en edit-/view-onlyrechten. De bredere TrackTimerTests-run bevat twee niet-gerelateerde bestaande dashboardlabelasserties die falen.

- Race Calendar bewaart bij Save distances en overige popupterugkeren het gekozen kalenderjaar. Bij Indoor 2026/27 sprong een bewerking van een wedstrijd in januari 2027 eerder naar Indoor 2027/28 doordat het wedstrijdjaar als terugkeerjaar werd gebruikt.

- Aanvullende dropdownreparatie: de select zelf start ook geen schilderactie meer. Een open native optiemenu kan mouseenter/mouseup naar onderliggende kalendercellen sturen; die leidden met de achtergebleven schilderstatus alsnog tot opslaan en dichtklappen. Randgrepen blijven de manier om periodisatieblokken te verlengen/verkorten.

- Het openen van de periodisatiedropdown veroorzaakt geen opslagactie meer. Een gebubbelde mousedown markeerde het startvak onterecht als gewijzigd; de nieuwe opslagblokkade sloot daardoor het keuzemenu voordat een fase gekozen kon worden. Opslaan gebeurt nu na een echte keuze of schilderactie.

- Gedeeltelijk opgeslagen jaarrijen in Year Planner zijn hersteld: de eerdere stroom verstuurde honderden parallelle dagverzoeken. Periodisatie gebruikt nu een atomair batchendpoint met bulkdatabasebewerkingen. Rij-plakken verandert de weergave pas na bevestiging; tijdens opslaan wordt nieuwe bediening tijdelijk geblokkeerd. Wedstrijddagen en rechten blijven beschermd.

- Een periodisatiedag naar `—` wijzigen verwijdert nu ook direct de kleur en sleepgrepen van een leeg blok. Een lege dropdownwaarde viel eerder onterecht terug op de oude fasekleur; de lege keuze blijft nu leidend.

- Meerdaagse races gebruiken de optionele inclusieve einddatum uit migratie `0127_raceevent_end_date`. Add race toont standaard één datum; `Multiple days` opent `Until`. Race Calendar en Year Planner ondersteunen overlap met de zichtbare periode en blokkeren periodisatie op iedere geselecteerde wedstrijddag. Neem migratie 0127 mee bij de Render-deploy.

- Race Calendar heeft Race Type met omlijningen volgens de Year Planner-legenda. Migratie `0126_raceevent_race_type` geeft alle bestaande races Race Other en moet bij de Render-deploy worden uitgevoerd. De dropdown onder Manage distances slaat automatisch op; atleten kunnen het gedeelde type alleen lezen.

- De HTTP 500 in Flex Planner is lokaal gereproduceerd en hersteld: het weekclipboard leest nu de al geordende segmenten van virtuele weergaveslots via `all()`. Een paginatest met gevulde AM- en PM-trainingen controleert dat de pagina opent en de weekinhoud bevat. De dynamische rijhoogte met minimum 48 px blijft behouden. De live Render-status na de rollback is nog niet bevestigd.
- Validatie van deze reparatie: alle 104 tests in `FlexPlannerAltTotalsTests` en `SlotModalSaveTests` slagen, evenals `manage.py check`.

- Flex Planner week kopiëren/plakken is afgerond in commit `fcb0b49`. De acties `c` en `p` staan per atleet/week; kopiëren gebruikt de zichtbare week, plakken blijft binnen dezelfde atleet en laat racecellen ongemoeid. Cel- en rijhoogtes groeien mee met de trainingsinhoud.
- De wijziging is lokaal gecontroleerd met `manage.py check`, template-compilatie en 12 gerichte Flex Planner-tests.
- De actuele Render-status moet na de door de eigenaar gemelde HTTP 500/rollback apart worden gecontroleerd. Een Render-dashboard-rollback kan autodeploy uitschakelen; bevestig daarom eerst de live deploy voordat nieuwe wijzigingen worden gepusht.

## Afgerond in main, 11–12 oktober 2026

- Polar Integration bevat A/B/C/D: ruwe rondes, samples, tempoverwerking en één overzicht met kilometers per tempozone en HR-zone.
- Type D reproduceert de gecontroleerde voorbeeldtraining: tempo Z1 7,6 km / Z3 5,4 km; HR met de besproken geschatte grenzen 3,8 / 3,9 / 3,6 / 1,7 / 0,0 km. Dit voorbeeld is een rekentest, geen algemeen aanbevolen HR-profiel.
- Overlappende Polar-pauzemarkeringen tijdens aantoonbare beweging verbergen de loopdata niet meer. Regels uit de aangeleverde JSON zijn lokaal gecontroleerd; persoonsgegevens zijn niet als testfixture gecommit.
- Type D heeft eigen opgeslagen HR-grenzen per atleet en migratie `0096_polar_analysis_settings`. AI-toelichting gebruikt de bestaande API-configuratie en heeft een zichtbare terugval als die ontbreekt.
- Polar-knoppen hebben witte tekst op gevulde achtergronden. AYC-, Flex- en Trainer Planning-popups staan buiten de teambekleding; ook de AYC-`today`-popup wordt direct onder `document.body` geplaatst zodat de Bootstrap-backdrop de dialoog niet afdekt.
- DCO Other heeft werkende Vitals, behoud van het geopende blok en Show NA-filter.
- Laatste applicatiecommit vóór deze documentatieronde: `fcb0b49`. De documentatie-overdracht wordt op `main` bijgewerkt; de daadwerkelijke Render-deploystatus moet na een eventuele rollback nog worden bevestigd.

## Validatie en resterende beperkingen

- AYC-popupbewerkingen slaan nu op in hetzelfde actieve Flex Planner-plan waaruit de popup leest; een regressietest controleert dat de wijziging na opslaan zichtbaar is in zowel AYC als Flex Planner voor atleet en coach.

- Meeting requests zijn toegevoegd aan Athlete Settings en DCO Other Info Quality. Nieuwe aanvragen melden zich via een hoofdcoach-popup; de status/leeftijd blijft zichtbaar tot de atleet annuleert.

- Flex Planner toont een gekopieerde/persoonlijke atleettraining ook wanneer Base Planning voor dat dagdeel `Rest` bevat. De gedeelde trainertraining blijft op zo'n dagdeel verborgen; een expliciete persoonlijke override heeft voorrang.
- De Flex-popup volgt dezelfde bronkeuze als de cel: individuele Base Planning en expliciete Rest gaan vóór een gekoppeld trainerplan; datumblokken volgen de laatste `effective_from`.
- De AYC-trainingspopup laat een individueel Base Planning-slot niet meer overschrijven door een gedeeld Flex-basisslot. Een bestaande persoonlijke Flex-override blijft zichtbaar en bewerkbaar.

- De Flex/Base Planning-reparatie is met tien gerichte regressietests en `manage.py check` gevalideerd. In de bredere `SlotModalSaveTests`-reeks slagen 59 van 60 tests; alleen `test_shared_coach_can_save_vitals_for_accessible_athlete` faalt nog met HTTP 403 in plaats van 204. Dit betreft de aparte vitals-rechtenroute, niet de Flex-weergave.
- De 46 gerichte Polar-tests slaagden, inclusief Type D-berekening, HR-opslag en rechten. Django-check en migratiecontrole slaagden; beide zoneverdelingen zijn tegen de aangeleverde JSON gecontroleerd.
- Witte Polar-knoptekst en Type D zijn op 390/1440 px gecontroleerd. De popupblokkade is met de echte Flex/Trainer-openers gereproduceerd en opgelost voor AM/PM, lege/bestaande invoer en klikbaarheid van Save/Close. Vier gerichte Django-modaltests slaagden.
- C blijft een eerste versie: tempopieken rond stops en hervatten zijn niet altijd betrouwbaar te corrigeren. Type D gebruikt daarom bij voorkeur rondegemiddelden; zonder bruikbare rondes blijft de sampleanalyse conservatief.
- De HR-preset is geschat en moet per atleet beoordeeld worden. Een hoogste gemeten trainingshartslag is niet automatisch HRmax.
- Type D staat los van planning en evaluatie: automatische overname naar AYC is niet gebouwd. AI-uitvoer is een interpretatie, geen vastgestelde uitvoering of medische drempelmeting.

## Garmin — 31 oktober 2026

Trainer-only `Allow Garmin Connection`, de eigen dashboardtegel, OAuth2 PKCE, optionele AI-toestemming en `Withdraw AI permission` zijn toegevoegd. Intrekken blokkeert Garmin-AI en ontkoppelt; trainer uitschakelen doet hetzelfde. Garmin C valt zonder toestemming terug op vaste herkenning. De privacyverklaring beschrijft deze concrete werking. Render heeft de Garmin-appsleutels nodig voordat echt verbinden beschikbaar is. Activity Summary Push-ontvangst is nu geïmplementeerd; externe activering en een echte Garmin-push moeten nog worden bevestigd.

Validatie Garmin: 28 gerichte Garmin/Oura-tests geslaagd; `manage.py check`, migratiecontrole en lokale migratie geslaagd. De uitgebreidere `core.tests_polar_raw`-controle heeft vier bestaande fouten door SimpleNamespace-gebruikers in de toegangscontrole; alle vier zijn ook met de ongewijzigde HEAD-versie van polar_raw.py gereproduceerd. Overige Polar-raw-tests slagen.

## Garmin-ontvangst — 31 oktober 2026

De minimale Push-ontvanger, stabiele user-ID-koppeling en gecombineerde lijst (datum/afstand) zijn gebouwd. Migratie 0131 is vereist. De privé-URL staat voor beheerders op Garmin Connections onder Garmin receiving setup. De huidige API Tools-pagina was niet toegankelijk via computerbediening; de gebruiker moet de URL daar voor Activity Summaries/Push invullen en een activiteit synchroniseren. De automatische stroom is pas end-to-end bevestigd na die echte levering; synthetische tests bewaken nu identiteit, toegangsrechten, ongeldige batches, herhalingen en ontkoppeling.

Garmin C ziet vanaf migratie 0132 ook ontvangen activiteiten. Automatische Activities-ontvangst is op 31 oktober met een echte testactiviteit bevestigd door de eigenaar. Voor C-lapherkenning moet de eigenaar nu ook `ACTIVITY – Activity Details` inschakelen met dezelfde URL; dit deel is met synthetische push-/C-integratietests gecontroleerd en wacht nog op echte detailaanlevering.

Last active in MiLa is toegevoegd als kolom in Information Quality. Migratie 0133 voegt een leeg tijdstempelveld toe; AthleteLastActiveMiddleware registreert vanaf de uitrol interactief atleetgebruik. Er is geen historische backfill.

Migratie 0134 voegt RaceAttendance toe zonder bestaande RaceEntry-selecties te wijzigen. Attend verschijnt zonder afstand in Year Planner, AYC en Flex. AYC toont nu ook rechtstreeks gekoppelde afstandselecties onafhankelijk van het gekozen bronplan.

1 november: eigenaar toont echte Garmin POST met HTTP 400 terwijl summaries binnenkomen. De specifieke afwijsreden is nog onbekend. Afgewezen pushes loggen voortaan validatiefase, ondersteund berichttype, bytegrootte en uitsluitend bekende veldtypen/aanwezigheid en sample-/lapaantallen; geen inhoud, user-ID, token of ontvangst-URL. Een nieuwe ActivityDetail-resend na deploy is nodig voor de concrete diagnose.

Garmin-detailbatchfout gereproduceerd met door eigenaar aangeleverde Data Viewer-uitvoer: eerste activiteit mist distanceInMeters, waarna de ontvanger ook de overige geldige activiteiten afwees. Ontbrekende afstand wordt nu als ontvangen details zonder afstand/lapanalyse bewaard; de overige activiteiten worden verwerkt. Bestaande summary-afstanden worden niet gewist. De aangeleverde persoonsgegevens zijn niet in tests of Git opgenomen.

Diagnose tweede Garmin-training: de aangeleverde activiteit met 27 lapmarkeringen wordt lokaal verwerkt tot 26 bruikbare rondes, maar live ontbrak nog de detailsontvangst. Ontvanger logt nu na commit per activiteit een gehashte activity_ref, summary_stored/details_stored/ignored en rondeaantallen. Eigen Garmin-logger op INFO maakt ook succesvolle afleveringen zichtbaar in Render; geen ruwe data of IDs. Root cause van de ontbrekende live-aflevering is nog niet vastgesteld.
# Garmin-diagnostiek — 1 november 2026

Avg HR is toegevoegd vóór Last 15s HR in de klokjespopup. De gemiddelde HR wordt bij nieuwe overnames bewaard in loads/reps/splits en Watch-versie. Tests controleren afzonderlijke HR-gemiddelden, tijdweging bij het 3750m-blok en onbekend blijven bij ontbrekende dekking. De eigenaar doet de visuele controle.

HR-correctie samengevoegd Main-blok: het 3750m-blok na de korte series neemt nu de laatste-15-seconden-HR van zijn laatste bronlap over. De korte 12s-rep behield al correct haar samplegemiddelde; het ontbrekende veld zat bij het samengestelde lange blok. Tests bewaken beide waarden en houden ontbrekende HR onbekend.

Last 15s HR is toegevoegd aan de AYC-klokjespopup voor reps en afstandssplits. Nieuwe Use AM/PM-overnames bewaren de bestaande sampleberekening in loads, afgeleide details en Watch-momentopname. Regressietests bewaken bronberekening, ontbrekende meetdekking, de korte laatste split en behoud bij Watch/Plan-wisselen. Eerdere overnames zonder opgeslagen HR moeten eenmaal opnieuw worden overgenomen om die kolom te vullen; resenden is niet vereist. Visuele controle door de eigenaar.

De duurloopregel is uitgebreid naar 500m-splits. Een anoniem numeriek voorbeeld met tien gelijkmatige 500m-laps plus 22 m wordt één blok; de klokjespopup behoudt alle elf splits. Een terugkerend snel/langzaam-patroon blijft uitgesloten van de duurloopregel. Visuele controle door de eigenaar.

De klokjespopup van een duurloop toont nu kilometerlaps en het laatste korte restant in plaats van alleen één totaalregel. Het kalenderblok en gemeten totalen blijven gelijk. Regressietests bewaken 27 kilometerlaps plus 300 m, behoud van de trage stopkilometers en omrekening van GPS-afwijkingen naar kilometertijd. De eigenaar doet de visuele controle.

Duurloopherkenning: gelijke kilometerlaps met enkele losse vertragingen worden als doorlopend blok voorgesteld; herhaalde timerpauzes, duidelijke herstelpatronen en FIT-intensity bewaken intervalgevallen. Timer-/bewegings-/kloktellers uit nieuwe ActivityDetails worden per lap bewaard en doorgegeven aan de herkenning en AI. Ontbrekende informatie blijft onbekend. FIT-lap_trigger en intensity zijn apart gemapt. De synthetische duurloop van 27,3 km met twee trage kilometers verschijnt als één blok, ook na overname met opgetelde duur. Geen migratie nodig. De bredere Polar-raw-suite heeft nog de vier eerder gedocumenteerde SimpleNamespace-toegangsfouten; de overige 24 tests slagen.

Reptijdcorrectie na Use AM/PM: herhaalde reps tonen tijd omgerekend naar de herkende afstand (bijvoorbeeld 12 s / 62,95 m wordt 19,06 s / 100 m). Ruwe laps en loadtotalen blijven ongewijzigd; gemeten seconden blijven apart in de afgeleide repgegevens bewaard. Het doorlopende blok houdt zijn opgetelde gemeten duur. Ook bestaande Watch-trainingen en het klokje bij een actieve Plan-versie worden uit de bewaarde ruwe Watch-data berekend. 23 gerichte tests en manage.py check slagen.

Watch/Plan-keuze: `p/w` staat nu naast het klokje en opent een aparte keuzepopup. De actieve trainingsversie bepaalt de kalender en totalen; de opgeslagen Watch-onderdelen, loads en reptijden blijven behouden bij kiezen van Plan. Het klokje blijft ook bij Plan beschikbaar. Migratie 0136 voegt de Watch-momentopname toe; bestaande Watch-slots met een planmomentopname worden bij de eerste wissel opgevangen. Twaalf gerichte tests slagen, waaronder herhaald beide kanten op wisselen voor AM en PM en behoud van klokresultaten. Django-check en migratiecontrole slagen. Visuele controle doet de eigenaar.

Use AM/PM bewaart vanaf migratie 0135 het oorspronkelijke plan in een aparte momentopname. De klokjespopup kan dat via `p` herstellen met de bestaande trainingbewerkrechten. AM/PM, herhaalde overnames, lege slots, atleetisolatie en coachrechten zijn getest. De 100 gerichte slot-/Watch-tests en vijf aanvullende snapshottests slagen, evenals manage.py check. Visuele controle wordt op verzoek door de eigenaar uitgevoerd. Eerder overschreven plannen kunnen niet automatisch uit deze nieuwe opslag worden teruggehaald.

Reptijden na Use AM/PM: de korte series en het doorlopende blok krijgen nu hun eigen gemeten laps. Het doorlopende blok toont de opgetelde bloktijd in plaats van de tijd-/temporange van alle Main- en herstellaps. De repdetailweergave wordt bij bestaande opgeslagen Watch-trainingen bij het lezen vernieuwd. Gerichte tests bewaken beide opnamevormen, uitsluiting van herstel/CD en behoud van ruwe loads.

Aanvulling korte series: de beschrijving toont nu ook de zone/het zonebereik van de 100m-werk-laps, afzonderlijk van herstel en het doorlopende blok. Gerichte regressietests bewaken gemengde werkzones, één bekende zone en ontbrekende zonegegevens.

De eigenaar heeft succesvolle detailontvangst en Garmin C-weergave bevestigd voor de drie gemelde activiteiten, inclusief 26 bruikbare laps van de hoofdtraining. Het oorspronkelijke afleverprobleem is voor deze activiteiten hersteld; welke herhaalpoging ze afleverde is niet vastgesteld. Vervolgwijziging: korte werk/herstelseries plus een doorlopend blok en eventueel CD worden structureel herkend vóór de AI/oudere dominante-afstandregels. Anonieme numerieke regressievoorbeelden bewaken beide opnamevormen en behoud van gemeten laps/loadtotalen. De bredere Polar-raw-suite houdt de vier reeds gedocumenteerde SimpleNamespace-fouten in de toegangscontrole; de overige 24 tests slagen.

Het coachoverzicht toont nu ontvangst en detailontvangst per activiteit plus bruikbare laps; FIT-uploads zijn afzonderlijk gelabeld. Dit maakt ontbrekende detailaflevering te onderscheiden van ontvangen details zonder bruikbare laps. De oorzaak van de ontbrekende details van de gemelde hoofdtraining is hiermee nog niet vastgesteld; deze wijziging verandert de ontvangst/opslag niet.

## Information Quality — gemiddelde

ALL-rij toegevoegd boven de atleten, als ongewogen gemiddelde van de getoonde percentages per kolom, afgerond op hele procenten. NA/afgeschermde waarden worden overgeslagen; nul telt mee. Twee gerichte paginatests en manage.py check slagen. Visuele controle door de eigenaar.

## Automatische Oura-import — 1 november 2026

Gebouwd met opt-in in Athlete Settings, automatische opslag van de eigen apparaattijdzone en een Render-achtergrondcontrole. Het lokale schema is 06:30–08:00 iedere tien minuten en daarbuiten ieder heel uur. Readiness moet numeriek geldig zijn; uitsluitend lege vitalsvelden worden gevuld met de bestaande importregels. De schrijver is gedeeld met de handmatige import en vergrendelt de atleet om gelijktijdige writes te serialiseren. Databaseclaims voorkomen dubbele automatische pulls; toestemming, koppeling en opt-in worden vóór schrijven opnieuw gecontroleerd. De tijdzone-update en achtergrondimport veranderen Last active niet. Migratie 0137 lokaal uitgevoerd; Django-check en migratiecontrole slagen. Oura- en schematests slagen. De achtergrondthread start bij Render-WSGI; continue uitvoering vereist een niet-slapende webservice. Live automatische import moet na deploy en opt-in nog worden bevestigd. De eigenaar doet de visuele controle.

Garmin C ondersteunt nu samenvoegen van twee of drie afzonderlijke opnames via expliciete WU/Main/CD-rollen, met een nieuwe preview en de bestaande Use AM/PM- en Watch/Plan-opslag. Gerichte combinatie-, Main-rep-, Garmin C- en Watch/Plan-tests plus manage.py check zijn uitgevoerd. De eigenaar controleert de interface visueel.

Garmin Combine: het benodigde script wordt onafhankelijk van de Oura-import geladen. Een echte AYC-paginatest zonder Oura bewaakt dat de functie beschikbaar blijft.

Render-timeout bij het openen van Garmin C op 1 november: traceback wachtte tijdens URL-initialisatie op de modulelock van requests, terwijl Oura kort na de WSGI-start achtergrondimports uitvoert. WSGI initialiseert nu de URL/view-modules vóór het starten van de poller; een afzonderlijk Python-proces test de koude importvolgorde. Sara’s drie aangeleverde activiteiten zijn lokaal daarnaast zonder externe AI-aanroep verwerkt (3/26/3 laps).

Garmin Combine wordt nu in hetzelfde paginascript als de Garmin-bediening opgenomen, zonder afzonderlijke static-aanvraag. De AYC-regressietest voert de daadwerkelijk gerenderde functie uit in JavaScript; alleen een aanwezige script-URL gold eerder ten onrechte als voldoende controle.

Garmin C: live diagnose van de opname met 39 laps toonde dat meerdere oorspronkelijke 500m-groepen pas na de half-lapcontrole tot 24×500m werden samengevoegd. Die uitkomst wordt nu opnieuw tegen de gemeten work/work/recovery-structuur gecontroleerd, zodat 12×1000m ontstaat. Het klokje verwerkt de halve laps samen inclusief tijd en HR. Regressie gebruikt de daadwerkelijk aangetroffen meerblokbeschrijving; ook een misleidende herstel-lap tussen de helften wordt getest.

Garmin C: lang blok vóór korte reps kan niet langer stil verdwijnen uit een uitsluitend korte-repbeschrijving. Afwijkende WU/CD-classificatie kon bovendien tekstuele WU/CD dubbel bovenop de gemeten lapafstand laten tellen; de AYC-totalen sluiten nu de gemeten grenslaps aan, ook voor oudere opgeslagen Watch-loads. Regressies controleren behoud van het lange blok, ongewijzigde zones en exact eenmaal tellen van alle gemeten meters.

Gemengde Garmin-opname met 29 laps: een reeks kilometer-aanlooplaps maskeerde de volgende korte versnellingen en afwisselende 200/150m-reps. Nieuwe relatieve work/recovery-herkenning bewaart alle elf korte werk-laps, aanloop en uitloop. Regressies bewaken de screenshotreeks, uitsluiting van doorlopend lopen, geen externe AI bij sterke structuur en geen verwarring tussen gelijk lange werk-/herstel-laps in het klokje.

Korte gemengde Garmin-trainingen zijn compacter: afstandsgroepen vervangen losse segmenten per rep, met behoud van de klokvolgorde. Josefine-regressie bewaakt 2400m + 4×50m + 6×200m + 6×150m en 1850m CD, inclusief de laatste snelle rep vóór CD. Djamell behoudt zijn gemeten vijf 200m- en vier 150m-reps en twee versnellingen; de afzonderlijke lange stop blijft buiten de werkreps.

Watch-terugwandelen telt niet langer als Z1/hardloopafstand: gemeten laptempo strikt trager dan 10:00/km wordt uitgesloten van AYC-sessie/week- en gedeelde trainingsstatistieken. Bestaande Watch-overname hoeft niet opnieuw geïmporteerd. Stats-cacheversie vernieuwd. Regressies bewaken de exacte grens, andere zones, ongewijzigde ruwe data en nul kilometers zonder planterugval wanneer alle laps wandelen zijn.

Wojtek-regressie: losse opname met twaalf werk/herstelparen wordt 5×200m + 7×150m, inclusief 174.91m als 150m. De uitbreiding is beperkt tot complete afwisselende Main-opnames zonder aanloop; Josefine- en Djamell-regressies blijven slagen.

Nathan-regressie: vijf ongeveer acht minuten durende werkblokken, ieder opgesplitst in 1000+1000+rest met circa 90s herstel, worden als 5×8′ beschreven. Klokreps voegen de drie werklaps samen. Regressies bewaken 480/483/477/482/483s, exacte gemeten sessiemeters onafhankelijk van gewijzigde zonesnelheden en afwijzen van ongelijke tijdsblokken of ontbrekend herstel. Eerdere korte-repherkenning blijft getest.

Nathan-uitloop met twee kilometerlaps en een restlap van 155m viel onder de oude minimumgrens van drie volledige autolaps. Herkenning accepteert nu twee volledige autolaps plus restant; nominale beschrijving 2150m Z1, drie splits en 2162.83m gemeten blijven behouden. Expliciete herstel-/pauzefeiten worden nog steeds gecontroleerd.

Garmin-opname van circa 1480m met twee laps was onterecht niet combineerbaar doordat de UI ook voor WU/CD een Main-beschrijving vereiste. WU/CD vereisen nu uitsluitend gemeten laps en bruikbare totalen; de gegenereerde Main-eis geldt alleen voor de Main-rol. Combinatietests dekken onbekende structuur als WU/CD en weigering als Main.

Garmin D toegevoegd als afzonderlijk model met dezelfde C-structuur en gemeten kilometers, maar HR-zonecontrole vanaf 400m of 50s. Nathan-regressie maakt 5×8′ Z2 van de C-zone Z2>Z3 op basis van de eind-HR per volledig blok. Grenswaarden, ontbrekende data, korte reps, meetafstand, toegang en Watch/Plan-rondegang zijn getest. Migratie 0138 voegt watch_d als bronkeuze toe.

WU/CD-weergave in Garmin C én D vereenvoudigd tot één afstandgewogen gemiddeld tempo; geen deel-tijdranges of deel-temporanges meer in de kalenderpillen. Dit geldt direct voor bestaande overnames. De blijvende afspraak dat algemene Garmin-wijzigingen beide modellen volgen staat in AGENTS.md.

Garmin C/D-weergave afgestemd op trainingsbasis: tijdsblokken tonen alleen tempo, afstandsblokken reptijd plus tempo. Dit werkt bij bestaande opgeslagen Watch-trainingen door de pagina opnieuw te laden. Regressies testen minuten, seconden en afstandsreps in beide modellen.

Staff Team Overview bundelt Sleep length, Sleep quality, Morning HR en HRV in één Daily vitals-tab met gemiddelde en low–high-range per cel. HR zones, veertiendaags venster, drie-metingenvoorwaarde en privacyfilters blijven behouden. Tests dekken alle vier kolommen, ranges, oude links, Show NA, nulwaarden en uitsluiting van een oude uitschieter.

Camp details heeft Comments na Accommodation, met automatische opslag en bestaande deelnemerrechten en Copy/Paste. Migratie 0139 voegt camp_comments toe aan de whereabout. Gerichte coach-/atleetopslagtests en toegangsregressie slagen.

Kane-regressie: lange herstelpauze liet de oorspronkelijke herkenning na twee werkblokken stoppen en verborg een derde circa 3000m-lap en twee 1000m-laps. Prefixafkapping is geblokkeerd. Voor deze complete herhaalde werk/herstelreeks verschijnen nu Distance (3×3000m + 2×1000m) en Time (3×10′ + 2×3′), beide met alle meetgegevens en C/D-zoneverwerking. Tests bewaken beide previews, vijf klokreps en identieke meetkilometers.

Camp details heeft een doorlopende rijtelling voor alle deelnemers, inclusief coaches. De nummers worden na iedere sortering opnieuw vanaf 1 bepaald; geen model- of identiteitswijziging.


Garmin C/D End HR is aangepast naar laatste 10% van de gemeten repduur (minimaal 15s, onder 15s Avg HR). Volledige samengestelde reps tellen als één tijdvenster. Gerichte regressies dekken venstergrenzen, meerdere laps, korte reps, ontbrekende oudere samples en D-zonecontrole; Polar-weergave blijft ongewijzigd.


Stats-atleetgrafiek toont nu gestapelde weekafstanden per zone met Z1 onderaan, zonekleuren, legenda en tooltips. Regressie bewaakt gemeten Watch-kilometers, uitgesloten wandelen, zonevolgorde en gelijke som van stapelhoogtes en totaal.


Year Planner: groeps-Basis-periodisering kan weer worden uitgerekt/ingekort en in batches opgeslagen. De lockqueries sorteren expliciet op datum, zodat de nullable atleetnaam uit de standaardmodelsortering geen outer join veroorzaakt die PostgreSQL bij SELECT FOR UPDATE weigert. Regressie controleert Basis-opslag, verlengen, inkorten, gescheiden atleetdata en SQL zonder nullable atleetjoin.


DCO-meerzonepillen: de Flex-kleurroutine is verplaatst naar een gedeelde templatepartial en wordt nu ook in DCO toegepast. Regressies bewaken Robins z2>z3-voorbeeld, omgekeerde ranges, samengestelde zones, T-ranges en éénzonepillen.


Mob/Tech-foto’s toegevoegd in de trainingspopup, met uploadpreview, verwijderen bij Save en privé thumbnails/groot openen. Opslag en verkleinen via Pillow/database; migratie 0140 vereist. Tests dekken upload, invalid files, aantallimiet, toegangsrechten, AYC-persoonlijke kopie, toekomstige bewerkgrens, foto zonder tekst, dagkopie en behoud bij tekstwijziging.


Mob/Tech-fotolinks zijn nu gekoppeld aan de stabiele TrainingSlot-id. AYC maakt segmenten bij opslaan opnieuw aan; oude segmentlinks konden daardoor 404 geven. Persoonlijke foto’s volgen coachtoegang tot de atleet, ook bij een persoonlijk plan met een andere eigenaar. Tests dekken herhaald opslaan met dezelfde foto-URL, thumbnails en deze toegangsgrens.


Garmin C/D missen geen 300m-reps meer bij volledige afwisselende 400/300m-opnames met herstel. Een aparte middelgrote-repregel houdt beide afstandsgroepen en hun nominale lapkoppeling vast; de bestaande korte-rep- en lange-intervalregels blijven behouden. 55 gerichte structuur-, D- en pushtests slagen, inclusief twaalf klokreps in bronvolgorde en negatieve patrooncontroles.


De exacte 5480m/32:32-regressie bevat zes 400m-reps, zeven 300m-reps, een gesplitst herstel voor de laatste rep en geen eindherstel. De middelgrote-repregel gebruikt 1.4 als relatieve snelheidsgrens (de gemeten hersteljogs vielen net onder 1.5). Alle dertien werkreps blijven in C/D-klokvolgorde staan; er wordt geen ontbrekende 400m-rep bij verzonnen.


Klokfix voor gemengde Garmin-reps: de twee Z4-laps binnen 7×300m Z3>Z5 werden ten onrechte overgeslagen doordat alleen bereikseindpunten werden gematcht. Volledige zonebereiken en expliciete nominale repidentiteit zijn hersteld voor C/D; bestaande Watch-trainingen profiteren bij herladen zonder opnieuw importeren.


AI-herkenning uitgebreid met gevalideerde bronlapgroepen voor Garmin C/D. De 18-lap-regressie ondersteunt 2×8′ + 4×4′ ondanks een eerste rep over drie laps, een 4:13-rep en een lange voorafgaande stop. Distance/Time, samengestelde End HR en gemeten totalen zijn getest met gemockte AI-output; de echte modelrespons is niet op productie aangeroepen. Gerichte regressies: 72 tests, manage.py check en migratiecontrole slagen; geen migratie nodig.


Alternative Z2>Z3 telde volledig als de eerste zone. De actieve tijd wordt nu gelijk verdeeld over alle bereikzones in serverstats/AYC én Flex-browserberekening. Tests dekken het 20′ Z1 // 15×3′ Z2>Z3 // 10′ Z1-voorbeeld, losse segmenten, drie zones, dalende ranges en uitsluiting van loopkilometers.


De 18-laptraining kreeg nog geen minutenkeuze omdat de eerdere uitbreiding van een geldig AI-antwoord afhing. Nu leidt lokale herkenning dezelfde gevalideerde lapgroepen af, waarna de volledige Garmin C- én D-endpointtest zonder AI-toestemming aantoonbaar Distance/Time teruggeeft met 2×8′ Z2 + 4×4′ Z2, WU 2000m en CD 1100m. De eerste rep blijft uit drie laps bestaan; alle bronmeters en seconden blijven identiek.

Garmin C/D: één reeks N×T minuten krijgt nu ook een Time-optie, onafhankelijk van wisselende werkafstanden. Screenshotregressie bewaakt zeven gemeten reps (242, 241, 243, 242, 242, 245, 243s), WU/CD en behoud van alle bronmetingen in C en D. D bewaart de repmetadata per alternatief. Algemene voorbeelden 3×2, 5×6 en 9×10 minuten en negatieve patrooncontroles zijn gedekt. 36 gerichte tests en manage.py check slagen. Geen layoutwijziging; visuele desktop-/mobielcontrole en Render-deploy nog niet geverifieerd.

Garmin C/D, 33-lap gemengde opname: korte-repherkenning stopte na vijf versnellingen en verborg langere Main-series en CD. Herkenning bewaart nu zes versnellingen (laatste heeft 16s overgang), circa 900m tussenlap, 3×800m, 5×500m en circa 1000m CD. Regressie dekt vaste herkenning zonder externe AI, alle vijftien gemeten klokblokken in C/D, ongewijzigde bronmeters en afwijzen van een onvolledige afwijkende serie. 70 gerichte tests en manage.py check slagen. Geen layoutwijziging; visuele mobiele/desktopcontrole en Render-deploy nog niet bevestigd.

Alternative accepteert `+` naast `//` voor losse blokken. Voorbeeld 25'z1 + 3*10' z2 + 25'z1 elliptical levert 50 minuten Z1 en 30 minuten Z2. Opslag voor AM/PM, bestaande gecombineerde teksten, base-slots, stats/AYC en Flex-browserberekening zijn gecontroleerd; haakjes en zonebereiken blijven intact. 20 gerichte Alternative/Flex-tests, 12 Main/Watch-regressies en manage.py check slagen. De echte Flex-JavaScriptfuncties geven voor plus, dubbele slash en gemengde separators dezelfde 80 minuten. Geen layoutwijziging; visuele desktop-/mobielcontrole en Render-deploy niet geverifieerd.

Staff Team Overview: Injury/Issue Overview-tab toegevoegd met vijf statusbolletjes per toegankelijke atleet voor de laatste vijf ingevulde evaluaties (datum/AM-PM, nieuwste rechts). Groen Fit, geel Some issue, rood Serious issue; onbekend/ontbrekend grijs. Trainingsevaluatieprivacy en training_reports_enabled blijven leidend. Vier gerichte regressies en 37 bestaande PlanningOverview-tests slagen; manage.py check slaagt. Geen migratie nodig. Compacte tabel zonder desktop-minimumbreedte; visuele mobiel-/desktopcontrole en Render-deploy nog niet geverifieerd.

Injury/Issue Overview uitgebreid: schuifje 5–25 evaluaties, standaard 5, direct zonder pagina-herladen. Klik op een bestaande evaluatie opent een alleen-lezen popup met naam, datum/AM-PM, issue-status, oorspronkelijke effective_status met teken/label, RPE en evaluatiecommentaar. Ontbrekende evaluaties zijn neutraal en niet aanklikbaar; afgeschermde data komt niet in de popup-attributen. Zeven gerichte tests, 37 bestaande PlanningOverview-tests en manage.py check slagen; de JavaScriptbediening voor 5/13/25 en drie statussen is apart uitgevoerd. Mobiele wrapping en scrollbare popup ingericht; visuele desktop-/mobielcontrole en Render-deploy nog niet geverifieerd. Geen migratie nodig.

Injury/Issue Overview: See training toegevoegd met juiste AM/PM-keuze, persoonlijke/Flex-/Watch-override, expliciete lege override en base-/rustplanning. Comments coaches krijgt een +, eigen commentaar per auteur en dezelfde initialen/trainerkleur als Desired Improvements. Migratie 0141 lokaal uitgevoerd; Render moet deze via de bestaande migratiestap toepassen. 14 gerichte tests en 37 PlanningOverview-regressies slagen, plus manage.py check en migratiecontrole. De JavaScriptbediening voor See training/terug/eigen-commentaar is apart uitgevoerd. Visuele desktop-/mobielcontrole kon niet worden afgerond doordat de browser de lokale testpagina niet bereikte; Render-deploy nog niet geverifieerd. Geen lokale database of testpreviewbestanden committen.

Strength (voorheen Main 2) is overal vrij tekstveld: gedeelde Trainer/AYC/Flex-modal, baseplanning, standaarden en trainingsdetails. Het interne type CORE2 blijft behouden; migratie 0142 past alleen het zichtbare keuzelabel aan en is lokaal uitgevoerd. Zelfstandige Strength-training is toegestaan. Bestaande teksten blijven behouden en worden na alle Main-blokken weergegeven, inclusief mobiel en compacte core-only-weergave. Strength is uitgesloten van loopafstand/looptijd/zones; stats-cacheversie v21. Nieuwe invoer wist oude numerieke parsevelden; meerregelige standaarden blijven intact. Gerichte formulier-/opslag-/weergave-/stats- en rechtenregressies slagen, evenals manage.py check en migratiecontrole. Volledige core-suite en visuele desktop-/mobielcontrole niet uitgevoerd; Render-deploy nog niet geverifieerd.

Trainingsvolgorde: één kolom met standaard WU-Mob/Tech-Strength-Sprint-Main-Alternative-CD. Sleepgreep en ↑/↓ verplaatsen de velden per training; opgeslagen TrainingSlot.segment_order en display-klonen volgen dit in Trainer Planner, AYC, Flex en trainingsdetails. Trainingscellen tonen losse regels. Meerdere Main-blokken blijven onderling in bronvolgorde. Volgorde reist mee met dag-/weekkopieën, standaarden en Watch/Plan-versies; alleen verplaatsen behoudt gemeten Main-loads. Migratie 0143 lokaal uitgevoerd; Render moet deze via de bestaande migratiestap toepassen. 65 verschillende gerichte regressies slagen (segmentvolgorde, Strength, Watch/Plan, Injury-overzicht, Flex-totalen, mobiele AM/PM-prefill en rechten), plus manage.py check en migratiecontrole. De werkelijke formulier-JavaScript is apart uitgevoerd voor pijltjes, drag/drop, verborgen velden en read-only. Geen visuele desktop-/mobielcontrole of Render-deploybevestiging; volledige core-suite niet uitgevoerd.

Strength-weergave: het automatisch toegevoegde voorvoegsel `Strength:` is verwijderd uit het vrije Strength-segment in Trainer Planner, AYC en Flex, inclusief de oudere AYC-variant. Alleen de ingevoerde tekst wordt getoond; de veldnaam Strength blijft behouden. Negen gerichte Strength-tests en manage.py check slagen. Geen migratie nodig; visuele productiecontrole nog niet uitgevoerd.

Trainingspopup compacter en beter bedienbaar: Add photos staat naast Strength; nieuwe uploads gebruiken CORE2 en verschijnen daar ook in de training. Bestaande Mob/Tech-foto’s blijven ongewijzigd, inclusief oude uploadcompatibiliteit en privélinks. Maximaal vijf foto’s gezamenlijk; Strength met uitsluitend foto’s is geldig. De hoofdknoppen staan buiten het scrollbare velddeel in een vaste footer; Save/Load standard staat eronder helemaal onderaan. AYC stuurt Strength-uploads en verwijderingen apart mee. 48 verschillende gerichte regressies slagen (foto’s, Strength, segmentvolgorde, Watch/Plan, mobiele AM/PM en gedeelde rechten), plus manage.py check en migratiecontrole. Geen migratie nodig. Visuele desktop-/mobielcontrole en Render-deploy nog niet geverifieerd.

Trainer Planner-meerzonekleuren: de verouderde aparte routine toonde alleen de twee bereikseindpunten. Trainer gebruikt nu dezelfde gedeelde partial als Flex/DCO, zodat 12*400m Z2>Z4 drie gelijke stroken krijgt (Z2/Z3/Z4). Regressie voert de echt gerenderde JavaScript uit en controleert drie zones, dalende ranges, twee/één zone, samengestelde zones en T-ranges. Vier gerichte trainer-/printtests en manage.py check slagen. Geen migratie nodig; visuele productie-/mobielcontrole en Render-deploy nog niet bevestigd.

Garmin D HR Zx: de kolom toonde eerder de door de trainingsherkenning gecorrigeerde tempozone, waardoor niet-gematchte laps met End HR 178 op Z1 konden blijven. Elke manual/auto-regel krijgt nu een eigen HR-zone uit de getoonde hr_tail en atleetgrenzen, onafhankelijk van de herkenning en correctiedrempel. NA zonder tempo-terugval bij ontbrekende HR/grenzen. Regressies dekken de zes HR-waarden 171/173/174/175/178/178, ontbrekende gegevens, korte/onherkende regels en de daadwerkelijk uitgevoerde tabelrenderer. 39 gerichte Garmin-/Watch-tests en manage.py check slagen. Geen migratie; trainingsbeschrijving/loadcorrectie blijft ongewijzigd. Visuele productiecontrole en Render-deploy niet geverifieerd.

Aanvullende Garmin C/D-herkenning voor de 15-lap all-Z1-tempo-opname: duidelijke HR-werk/herstelstructuur geeft 6×1000m (bronlaps 1/4/6/8/10/12), mediane tussenpauze p356 en 1400m nominale CD. De 12:13-kilometer blijft herstel, niet werk. C houdt tempozones; D maakt de werkreps Z3 met de bestaande End-HR-controle. Nieuwe regel staat na gevalideerde lapstructuren, vereist complete HR, gelijke lange afstanden/vergelijkbare tijden en duidelijk HR-/snelheidscontrast, en laat afwijzingen ongewijzigd terugvallen. 87 gerichte tests slagen, inclusief echte C/D-preview zonder AI, zes klokreps, behoud van bronmetingen en negatieve duurloop-/onzekere-HR-/afstands-/herstelgevallen; na extra plausibiliteitsgrenzen slagen ook de drie directe regressies opnieuw. manage.py check slaagt. Geen migratie nodig. Volledige core-suite, visuele productiecontrole en Render-deploy niet geverifieerd.


## AI-afstandsgroepen (4 november 2026)

De bestaande AI-lapindeling ondersteunt nu ook target_meters naast target_seconds (per groep precies een doeltype). AI kiest de bronlaps en nominale afstand; de server valideert volledige, unieke dekking, chronologie, herstel en maximaal 8% afstandsafwijking. Geen nieuwe patroonherkenningsregel toegevoegd. Afstandsgroepen behouden alle gemeten meters/seconden en krijgen geen verzonnen Time-alternatief. Geldt voor Garmin C en D binnen bestaande AI-toestemming; bestaande vaste herkenningen blijven als voorrang/fallback bestaan. Regressie met gemockt AI-antwoord: 2000m WU, lange stop, 17x500m inclusief 531.92m-uitbijter en laatste werkrep; alle 17 kloktijden behouden. 88 gerichte tests en manage.py check geslaagd. Echte AI-service, Render-deploy en visuele productiecontrole nog niet bevestigd.


Garmin AI-diagnose (4 november 2026): C/D vraagt nu uitsluitend lap_structure/confidence in plaats van ook de oude segmenten/sets-optie. De oudere Polar-aanroep blijft compatibel. Per activiteit verschijnt een compacte status: toegepast, toestemming ontbreekt, serversleutel ontbreekt, servicefout, onbruikbaar/afgewezen antwoord of vaste herkenning zonder AI. Geen ruwe foutantwoorden of sleutels naar de browser. Productiecasus 17x500m nog niet bevestigd: lokale omgeving heeft geen serversleutel/atleet59; productiereden vereist de nieuwe status na deploy. 106 gerichte tests slagen, plus manage.py check. Bredere Polar Raw-tests hebben vier bestaande rechtenmockfouten (SimpleNamespace als user-id); de overige herkenningsasserties slagen na behoud legacycompatibiliteit.


Garmin herstellen na intrekken (4 november 2026): dashboard behoudt een hersteltegel bij garmin_ai_withdrawn_at, ook als de coachschakelaar inmiddels uit staat. In dat geval alleen uitleg om de coach Allow Garmin Connection te laten inschakelen; endpointrechten blijven ongewijzigd. Een bestaande verbinding zonder geldige AI-toestemming toont opnieuw het toestemmings-/OAuth-formulier. Intrekken verwijdert lokale tokens, remote ontkoppeling blijft best effort; nooit automatisch toestemming herstellen. Tests: 19 Garmin Connection-regressies en manage.py check slagen. Geen migratie; visuele mobiele/productiecontrole nog niet uitgevoerd.


Garmin timertijd (4 november 2026): C/D gebruikt geldige lap.timer_time voor getoonde duur, tempo en looploads; zonder positieve geldige timertijd blijft elapsed_time de fallback. splitTimeMillis en elapsedDurationMillis blijven de oorspronkelijke verstreken tijdlijn bevatten; HR-samples worden niet verschoven of afgekapt door de kortere looptijd. Loads bewaren elapsed_seconds zodat samengestelde End-HR-controle de bestaande bronklok blijft gebruiken. FIT-sessies gebruiken total_timer_time; Activity Details bewaren total_timer_s uit timerDurationInSeconds of summary.durationInSeconds. Bij precies één complete lap mag het gemeten activiteitstotaal als laptimertijd dienen; bij meerdere laps wordt geen pauze over laps verdeeld. Eerdere opgeslagen Activity Details zonder total_timer_s gebruiken ontvangen summary.duration_s bij preview, zonder databasewijziging. Regressie voor nieuwe en bestaande pushdetails in C en D: 17336m, 4676s verstreken, 4503s timer geeft 01:15:03 en 4:20/km, terwijl HR na timerseconde 4503 behouden blijft. 90 gerichte tests en manage.py check geslaagd; productie-/mobiele visuele controle niet uitgevoerd. Opnieuw openen herberekent previews; al via Use AM/PM opgeslagen trainingen moeten opnieuw worden toegepast voor de nieuwe looptijd.


FIT AI-toestemming (4 november 2026): uploadscherm bevat voor atleten een optioneel, standaard uitgeschakeld vakje met Save AI permission, apart van bestand uploaden. Geldt voor bestaande/toekomstige eigen FIT-bestanden inclusief Coros, zonder Garmin OAuth. Coach ziet alleen status/uitleg en kan nooit toestemming namens een atleet opslaan; endpoint controleert eigen atleet en uploadrecht. Migratie 0144 voegt fit_ai_consent_at, fit_ai_withdrawn_at en fit_ai_consent_version toe. Intrekken verwijdert geen bestanden en raakt Garmin-koppeling/toestemming niet. C/D kiest toestemming per activiteitbron: GarminActivity gebruikt FIT-toestemming, ontvangen Garmin-details blijven de bestaande Garmin-toestemming gebruiken. Geen AI zonder geldige toestemming of bij ingetrokken uploadrecht. Privacytekst bijgewerkt. 60 gerichte Garmin-/Watch-tests en manage.py check geslaagd; visuele desktop-/mobiele controle en productie-uitrol nog niet bevestigd.


Download originele FIT-upload (4 november 2026): Saved Garmin activities op het uploadscherm heeft Download original. GET-route garmin_upload_download retourneert ongewijzigde raw_file met veilige attachment-bestandsnaam, private/no-store en nosniff; oorspronkelijke ZIP blijft ZIP. Zelfde uploadrecht/toegankelijke atleet vereist; eigen atleet of bevoegde coach, geen Coach Tools-only of vreemde atleet, 404 zonder bronbestand. 21 gerichte tests en manage.py check slagen. Geen migratie. Kilometerafwijking Daan blijft open en vereist brononderzoek; deze wijziging maakt het bronbestand downloadbaar. Visuele desktop-/mobiele controle nog niet uitgevoerd.


FIT-uploadscherm: atleetkeuze navigeert direct naar ?athlete=id zodat opgeslagen activiteiten en Download original zichtbaar worden zonder verplicht nieuw bestand. Gerichte download-/paginatest en manage.py check slagen.


HR-zonecontrole bij gedeeltelijke/overlappende instellingen (4 november 2026): hr_zone beoordeelt elke meting tegen alle bruikbare expliciete bereiken. Precies een match geeft een zone; overlappende waarde (bijvoorbeeld 178 bij 169-178 en 178-184) blijft NA, zonder alle andere waarden uit te schakelen. Ontbrekende/ongeldige zone blokkeert geen eenduidige match elders. Een bovengrens zonder ondergrens na een ontbrekende zone blijft onbekend; er worden geen grenzen geschat. Ongewijzigde drempels voor D-trainingscorrectie en bronmeters/tijden. Regressie met opgegeven grenzen 151 / 152-168 / 169-178 / 178-184 / 188 dekt losse lapkolom en grenswaarden. 54 gerichte tests en manage.py check slagen; productie-/mobiele visuele controle nog niet uitgevoerd.


AI-setgrenzen en pauzes (4 november 2026): lap_structure.groups accepteert optionele set_start_laps met de eerste werk-lap per set. De AI kiest de setindeling; geen nieuwe lokale herkenningsregel. Validator vereist bestaande oplopende rep-starts, gelijk aantal reps per set, minstens twee reps per set en gemeten setpauzes minstens 1.5 maal de mediane gewone pauze. P en SP worden uit bronpauzes berekend, niet uit AI-getallen; alle laps blijven uniek/volledig toegewezen en meetmeters/tijden onveranderd. Langzame aanloop-overgang mag recovery zijn voor de eerste rep, maar geen lopende lap >=2m/s. Klok-/D-matcher bindt geneste AI-setlabels aan alle oorspronkelijke repidentiteiten. Regressie met 20x400m en AI-setstarts [4,24] produceert 2x(10x400 m Z2 p60) sp318, behoudt alle twintig klokreps in C/D en wijst verzonnen/ongelijke setstarts af. 93 gerichte tests slagen; AI-service/visuele productiecontrole nog niet bevestigd.


AI-herstel na afgewezen lapindeling (4 november 2026): validator levert optioneel een vaste servergeschreven afwijsreden per controlefase. Garmin C/D vraagt bij een ongeldig lapvoorstel maximaal eenmaal een nieuw volledig AI-voorstel met oorspronkelijke anonieme lapfeiten plus die feedback (extra verzoek maximaal 15s; bestaande toestemming blijft vereist). Tweede voorstel doorloopt identieke controles; bij falen blijft gemeten fallback met zichtbare afwijsreden. Geen ruwe servicefouten/modelpayloads of tokens in browserfeedback. Regressies dekken herstel van langzame overgang in warmup, een tweede afwijzing, exact twee verzoeken, behouden meetwaarden en succesvolle setindeling. 94 gerichte tests en manage.py check slagen. De productie-afwijsreden voor Daans opname is nog niet bevestigd; eerdere gemockte AI-test bewijst geen echte service-uitkomst.


AI-opdracht en confidence verduidelijkt (4 november 2026): strict Garmin C/D gebruikt een zelfstandige lap-only opdracht en systeembericht, zonder tegenstrijdige legacy segments/sets-instructies of oude schema-beperkingen. Opdracht benoemt gemeten werk/herstel/setgrenzen, langzame overgangslaps en grenzen van de bestaande validator. Geen andere confidencegrens: geldige numerieke score vereist 0.75-1.00. Afwijzing noemt nu exacte score of ontbrekend/ongeldig getal; bools/NaN/strings worden niet als score geaccepteerd. Legacy Polar-pad ongewijzigd. 95 gerichte tests en manage.py check slagen; echte AI-score/uitkomst voor productieopname nog niet geverifieerd.


AI-voorstel ter beoordeling (4 november 2026): automatische acceptatie blijft confidence >=0.75 vereisen. Een AI-voorstel met geldige score 0.50-0.75 kan na volledige identieke lap-/meetvalidatie als aparte keuze AI proposal — review worden aangeboden. Fallback blijft standaard geselecteerd; alleen expliciet kiezen vervangt fields/loads voor Use AM/PM. Ongeldige/ontbrekende laps blijven afgewezen. Zelfgerapporteerde modelscore is geen gemeten juistheidspercentage. Toestemming en maximaal een AI-herstelpoging ongewijzigd; C/D behandelen voorstel dezelfde wijze inclusief HR-correctie en klokmetadata. Regressies bewaken .70 zonder automatische acceptatie, afwijzing van verzonnen laps, optionele C/D-preview en ongewijzigde standaardvelden. 97 gerichte tests en manage.py check slagen. Echte productie-indeling en visuele controle nog niet bevestigd.


AI-reviewdiagnose: lage confidence maskeerde de eerste inhoudelijke meetfout omdat confidence eerder wordt gecontroleerd. Ook bij onvoldoende automatische confidence wordt nu de review-meetcontrole uitgevoerd; unieke afwijsredenen gaan samen naar de ene AI-herstelpoging en browsermelding. Ongeldige repindeling wordt nooit toegestaan door lagere reviewgrens. 13 gerichte AI-tests en manage.py check slagen.


Gerichte AI-repcorrectie (4 november 2026): de ene herstelpoging krijgt nu het oorspronkelijke numerieke AI-voorstel als assistant-context plus validatiefout. Alleen bekende structuurvelden/numerieke waarden worden teruggestuurd, geen willekeurige modeltekst. Repfouten zijn opgesplitst naar concrete lap-ID-volgorde, gemeten meters versus doelmeters, seconden versus tijdtarget, en langzame herstel-lap in werkrep. Lap-only opdracht verduidelijkt dat elke reps-entry precies een herhaling is en geen volledige set. 46 gerichte tests slagen; daarna 14 AI-tests met nieuwe herstelcontext-/foutdetailregressies en manage.py check slagen. Productievoorstel nog niet beschikbaar; geen bevestiging van de specifieke lapfout op productie.


Wandelen in AI-WU/CD (4 november 2026): een door AI aan warmup/cooldown toegewezen lap die volgens de bestaande >10:00/km-regel wandelen is, wordt binnen het gevalideerde voorstel behouden als niet-werkherstel. Geen nieuwe rep-/setherkenning; AI blijft de bronreps/setgrenzen kiezen. Wandelmeters verdwijnen uit boundary-tekst, blijven in bronloads en worden volgens bestaand beleid uitgesloten van loopkilometers. Voorkomt dat wandelende overgangslaps een verder geldig AI-voorstel geheel blokkeren en de fallback zonder pauzes terugbrengen. Regressie met verkeerd gegroepeerde bronlaps 2/3 en 43 geeft WU 3800m, CD 1450m, 2x(10x400m) p60 sp318 en bewaart alle assignments. 98 gerichte tests en manage.py check slagen; echte AI-productieuitkomst niet bevestigd.


AI-brondekking bij ontbrekende wandel-laps (4 november 2026): niet door AI toegewezen bronlaps worden uitsluitend wanneer ze onder de bestaande >10:00/km-wandelregel vallen als niet-werkherstel behouden. Geen lopende lap, rep of set wordt geraden. Ontbrekende lopende bronlaps blijven afwijzing, met exacte lap-ID-lijst voor de AI-herstelpoging en popup; te weinig werkreps krijgt een afzonderlijke melding met werkelijk aantal. Regressie laat AI stop/overgang/slotwandelen en wandelende setpauze overslaan en bewaart alsnog dezelfde volledige metingen/velden; weglaten van lopende WU wordt afgewezen. 98 gerichte tests en manage.py check slagen. Productie-AI-antwoord en resultaat nog niet bevestigd.


Trainingsstructuur-model opgewaardeerd (4 november 2026): Garmin C/D en FIT-AI gebruiken in strict_lap_structure nu standaard gpt-5.4-mini met reasoning_effort=low, zonder temperature. Dedicated WATCH_STRUCTURE_MODEL kan een expliciet compatibel reasoning-model instellen; bestaande globale OPENAI_MODEL blijft uitsluitend het legacy Polar-pad bepalen. Daardoor houdt een oude OPENAI_MODEL=gpt-4o-mini de nieuwe structuurherkenning niet tegen. Dezelfde parameters gelden voor de ene herstelpoging. Popup toont AI model: plus de werkelijk gekozen modelnaam, uitsluitend na AI-aanroep. Aanvankelijk overwogen zwaarste model is op verzoek van eigenaar niet gekozen; middenweg GPT-5.4 mini. Officiële API-bronnen: https://developers.openai.com/api/docs/models/gpt-5.4-mini en https://developers.openai.com/api/docs/guides/latest-model (reasoning-parameters). Lokale modelresolver tweemaal niet bereikbaar; keuze geverifieerd via opgehaalde officiële modelpagina. 99 gerichte tests en manage.py check slagen; verzoekparameters en modeloverride inclusief herstel getest met gemockte API. Geen lokale API-sleutel, dus geen echte modelaanroep of productie-kwaliteit/latentie bevestigd. Geen migratie nodig.


Activiteiten zonder afstand (4 november 2026): Garmin Activity Details missing_distance behoudt nu ook geldige hartslagsamples en beperkte summaryvelden activityType, average/maxHeartRateInBeatsPerMinute en activeKilocalories. C/D-summarykaart toont sport, aangeleverde gemiddelde/max-HR, actieve kcal en ontvangen HR-sampleaantal. Alleen indien Garmin geen HR-samenvatting levert, afzonderlijk benoemde samplegemiddelde/max; geen afstanden, pace of looploads geschat en geen AI-aanroep voor deze kaart. GPS/overige raw data blijven uitgesloten. Oude missing_distance-ontvangsten bevatten deze velden niet: nieuwe/resend Activity Details vereist; originele FIT-upload kan brongegevens ter inspectie leveren. 34 gerichte tests en manage.py check slagen; visuele desktop-/mobiel-/productiecontrole niet uitgevoerd.


Championships in Trainer Planner (5 november 2026): alle RaceEvent-records met race_type=championship van de planeigenaar verschijnen als extra rode pill in de juiste dagkop van elk trainerplan. Alleen evenementnaam; geen deelnemers, afstanden of deelnamefilter. Meerdaagse evenementen gelden inclusief einddatum en worden op de zichtbare weken begrensd. Meerdere evenementen leveren aparte pills; titels worden geescaped, breken af in smalle kolommen en blijven in Print weeks zichtbaar. Geen trainingsslots, kopieerdata of kilometers toegevoegd. Toegang volgt het bestaande plan-/coachbereik, ook gedeelde view-only coach. Vijf gerichte championship-/kleurtests en manage.py check geslaagd; geen migratie. Visuele desktop-/mobiele controle nog niet uitgevoerd.


Doorlopende Z1-laps (5 november 2026): opeenvolgende bekende Z1-looplaps worden standaard als een blok samengevoegd, inclusief laatste gedeeltelijke lap. Minstens twee positieve meetlaps, geen expliciete FIT rest/recovery/intervalmarkering, geen wandelen >10:00/km en geen duidelijk snelheidscontrast (max/min snelheid >=1.6). Alleen timerpauzes maken van Z1-laps geen reps. Bestaande bredere kilometerherkenning blijft fallback voor andere zonepatronen; AI-opdrachten (strict C/D/FIT en legacy) bevatten dezelfde Z1-prioriteit. Beschrijvingsafstand afgerond volgens bestaande 50m-regel; bronmeters/seconden onveranderd. Regressie Kane-waarden 1005.56+1000.39+234.197m geeft 2250m Z1 in C/D met en zonder AI, ook met timerpauzes, zonder AI-verzoek. 101 gerichte tests en manage.py check slagen. Geen migratie; visuele productiecontrole niet uitgevoerd.


Evaluatie per dagdeel (5 november 2026): desktop AM-/PM-previewhelften en mobiele AM-/PM-knoppen openen uitsluitend hun eigen evaluatie. Popup toont datum/dagdeel en actuele weergegeven training (alle tekstsegmenten in weergavevolgorde, veilig als tekst); Watch/Plan-keuze blijft gevolgd. Alleen zichtbare dagdeel wordt gevalideerd/opgeslagen; bestaand status/RPE/pain/commentaar en Watch-resultaat van het andere dagdeel blijven ongemoeid. Herinnering Evaluate opent de bijbehorende slot_index. Compacte flex-popup met scrollbaar middendeel, vaste ombrekende knoppen, 16px mobiele invoervelden, max92dvh en toetsenbordbediening desktop. 9 gerichte tests inclusief werkelijk uitgevoerde JS-open-/savehandlers, behoud PM bij AM-opslag, bestaande evaluatie-/pain-/herinnerings-/mobieltests en manage.py check slagen. Synthetische gerenderde popup visueel gecontroleerd in Chromium op 390x844 en 1440x900; mobiel 390px documentbreedte en dialoog volledig binnen viewport. Geen migratie; productiecontrole nog niet uitgevoerd.


Use AM/PM bewaart overige trainingsvelden (5 november 2026): toepassen van horlogeresultaten A/B/C/D vervangt uitsluitend WU, Main (CORE), Alternative (ALT) en CD. Mob/Tech, Sprint en Strength worden server-side niet herschreven, ook niet wanneer een oude browser lege/afwijkende waarden of fotoverwijderingen meestuurt. Bestaande segmentrecords, parsing, programmakoppeling en fotoverwijzingen blijven behouden; bij gedeelde/Base Planning-bron worden die onderdelen gekopieerd naar de persoonlijke override zonder de bron te veranderen. Segmentvolgorde wordt overgenomen van zichtbare bron; geen auto-WU/CD over meetvelden heen. Lege ontvangen WU/ALT/CD wissen die vervangbare velden. AYC verstuurt alleen de vier bedoelde teksten plus horlogedata; Alternative gebruikt fields.alt/alternative. Watch/Plan-snapshots bevatten de volledige bewaarde training. 81 gerichte Watch/Plan-, foto-, Strength-, volgorde- en Garmin-tests geslaagd; daarna 14 Watch/Plan-tests inclusief aanvullende lege-grenzen/auto-WUCD-regressie, plus manage.py check. Geen migratie of layoutwijziging; productiecontrole nog niet uitgevoerd.

## Garmin alternatieve activiteiten — 5 november 2026

C/D genereert nu uit opgeslagen niet-hardloopsport, duur en gemiddelde HR een ALT-tekst (HR + 10 voor de eigen zonegrenzen), met Use AM/PM naar alleen Alternative. Geen AI vereist, geen loopafstand geschat. Overige segmenten, foto's, plan-/watchbron en gemeten loopkilometers blijven behouden, ook bij persoonlijke overrides vanuit gedeelde trainingen. ALT-minuten blijven naast gemeten looploads in de weekstatistiek meetellen. Ontbrekende HR/grenzen blijven expliciet onbekend. Bestaande metingen zonder opgeslagen sport/HR moeten opnieuw worden aangeleverd; geen terugwerkende schatting.

Validatie: 98 gerichte tests (Garmin push/C/D, Watch/Plan, Alternative, foto's en volgorde), beide JavaScript-controles en manage.py check slagen. De echte kalender-renderfunctie met synthetische activiteitdata is op 390 en 1440 px gecontroleerd: tekst en AM/PM-knoppen passen zonder horizontale overflow; PM kiest ALT en het juiste dagdeel. Geen migratie nodig. Render-rollout/productiegegevens niet onafhankelijk geverifieerd.

## AI-groepering van kilometerlaps — 5 november 2026

Casus vier blokken van drie kilometer-autolaps met ~450m/~120s jogherstel: de screenshot meldde onvoldoende confidence plus afgewezen herstelgrenzen. Ook het correct gereconstrueerde testvoorstel werd door de generieke 1.4-snelheidsverhouding afgewezen (werk/herstel hier ~1.35); het oorspronkelijke ruwe AI-antwoord uit productie is niet onderzocht. Op verzoek blijft een drempel bestaan: minimaal 1.2 voor beide aangrenzende complete reps. De AI-opdracht legt automatische lapgrenzen versus repgrenzen uit met positieve en negatieve voorbeelden; geen nieuwe rules-based patroonherkenning en geen model-/kostenwijziging. Geen verlaging van de confidencegrens.

Regressie door de werkelijke C- en D-analysestroom met gemockte AI-responses produceert 4×3000 m Z2 p119 en vier klokreps met gemeten tijden 593/586/592/589s, met alle zestien bronlaps en meters behouden. Bij confidence 0.68 komt uitsluitend een AI-voorstel voor handmatige beoordeling beschikbaar; zonder toestemming wordt geen AI aangeroepen en geen nieuwe lokale 4x3000-herkenning toegepast. Grensgevallen boven/onder snelheidsratio 1.2, ontbrekend herstel, te lang/kort herstel en ongeldige bronindeling blijven getest. Echte AI-service-uitkomst voor de productieactiviteit en Render-rollout nog niet geverifieerd.

Validatie: 111 gerichte tests voor AI-structuur, bestaande herkenning, alternatieven, Garmin C/D en Watch/Plan plus manage.py check slagen. Geen UI- of migratiewijziging.


Garmin C/D AI-latentie (5 november 2026): automatisch goedgekeurde AI-indelingen worden 24 uur gecachet per atleet en exacte opdracht (inclusief meetwaarden, zones en model). C en D delen dit voorstel; actuele toestemming blijft voor ieder gebruik vereist. De standaard Django-cache is proceslokaal: andere workers/herstarts kunnen opnieuw AI vragen. Afwijzingen, reviews en servicefouten worden niet gecachet. Strict AI-verzoeken wachten maximaal 12s per eerste netwerkpoging en 6s voor één herstelpoging (voorheen 25+15); meerdere activiteiten kunnen nog steeds optellen. De popup onderscheidt confidence- of meetafwijzing, zonder twee confidencegrenzen achter elkaar. Screenshotcasus confidence 0,42 bewijst geen meetfout; stabiele live 4×3000-herkenning blijft onbevestigd. Geen lokale patroonherkenning of confidenceverhoging toegevoegd.


Vervolg screenshot 5 november: afwijzing betreft een Z3-Z5-lap in WU/CD/herstel, niet aantoonbaar de snelheidsgrens. Validator geeft nu exact lapnummer, zone en rol terug voor de ene AI-herstelpoging; de opdracht benoemt toegestane grenszones expliciet. Geen lokale repgroepering, versoepelde zonecontrole of confidenceverhoging. C/D laadt gemeten resultaten eerst en AI daarna; eerdere 12+6s-aanpassing alleen was onvoldoende voor de ervaren wachttijd. 109 gerichte Django-tests, manage.py check en JavaScript-tests voor preview, Garmin-combinatie en Alternative slagen. Previewtest controleert tonen vóór AI klaar is en behoud van gebruikersinteractie. Live modelkwaliteit en visuele mobiele controle nog niet bevestigd.


5 november — samengestelde repzones gecorrigeerd: AI-groepering 4×3000 m werkt volgens screenshot, maar C nam onterecht alle autolapzones samen. Zoneclassificatie gebruikt nu volledige repmeters en -seconden; regressies met echte tempoclassificatie controleren Z3-autolap/Z2-rep, geldig Z2>Z3 bij verschillende volledige reps, AI-review en D met/zonder HR-grenzen. 111 gerichte tests en manage.py check geslaagd. Productie-uitrol nog niet onafhankelijk bevestigd.


5 november — screenshot nieuwe activiteit: 24 circa 300m-reps in drie sets; fallback 2×500m Z1 is onjuist. De screenshot toont een algemene target-/repaantalfout; het werkelijke AI-voorstel is niet beschikbaar. Daarnaast zou ook een correct 3×8×300-voorstel stranden op 28-29s herstel en eerste rep 326,34m (>8% van 300). Deze vaste blokkades zijn aangepast volgens DATA_RULES; prompt en targetdiagnostiek verduidelijkt. Synthetische 48-lapregressie bewaart 24 klokreps, p29, sp178 en bronmetingen; negatieve tests voor te kort/te snel herstel en te grote afstandsafwijking. 112 gerichte tests en manage.py check geslaagd. Geen nieuwe lokale patroonherkenning; live AI-indeling nog niet bevestigd.


5 november — screenshot bevestigt toegepaste 3×(8×300m)-AI-indeling. Op verzoek wordt een zone onder 10% van de reps uit het samenvattende bereik gehouden: hier Z3>Z4 in plaats van Z3>Z5. Gedeelde telhelper voor C-repzones en D-HR-repzones; tests dekken 1/24, 1/10, 1/11, 1/4, behoud van bronzones/meters/tijden en D-HR-uitbijter. 114 gerichte tests en manage.py check geslaagd; Render-uitrol nog niet onafhankelijk bevestigd.


6 november — Alternative Use/Add aangepast op verzoek eigenaar. Use AM/PM vervangt ALT en wist WU/Main/CD; extra Add AM/PM schrijft alleen ALT. Beschermde trainingsblokken blijven behouden. 50 gerichte Watch/Plan- en Garmin C-tests, JavaScript-test voor echte renderer/knoppen en opslag en manage.py check geslaagd. Actieregel gebruikt flex-wrap voor mobiel; geen aparte visuele browsercontrole uitgevoerd. Vooraf analyseren/blijvende AI-opslag blijft uitgesteld.


6 november — Information Quality koppelt Vitals-NA aan Evaluated-NA en verbergt deze rijen standaard via Show NA. Getest: gevulde vitals zonder trainingen zijn NA, schakelaar herstelt rij, 0%-evaluatie blijft zichtbaar met normaal vitalspercentage, NA uitgesloten uit gemiddelde. 40 overige PlanningOverview/LastActive-tests geslaagd; de aangepaste vitalsregressie na toevoegen schakelaar afzonderlijk geslaagd; manage.py check geslaagd.


6 november — Hardware acces groepeert drie coachhardwaretegels op dashboard?section=hardware. 22 GarminConnection-tests en manage.py check slagen, inclusief coach-/nietcoachweergave, oude links en uploadzichtbaarheid. Responsieve Bootstrap-grid behouden; geen visuele browsercontrole uitgevoerd.


6 november — Trainer Planning opent standaard met 12 zichtbare weken (voorheen 4). De bestaande weekkeuze en navigatie blijven behouden; ongeldige weekinvoer valt terug op 12. Gerichte standaard-/expliciete-/ongeldige-weektest en manage.py check geslaagd.


6 november — Evaluations-tegel verplaatst van Dashboard naar Planning > Views, voor coaches en atleten. De instelling evaluations_enabled van de actieve coach/eigen coach en coach-tools-only-beperking blijven van kracht. Bestaande evaluatiepagina, rechten en inhoud ongewijzigd. Tegel gebruikt responsieve Planning-kolommen. Gerichte evaluatieflow en modulezichtbaarheid voor coach/atleet plus manage.py check gecontroleerd.


6 november — Under Dev-tegel en Modules-schuif gerealiseerd; Stats/Hardware acces naar submenu. 24 gerichte tests (module standaard uit, opslaan aan/uit, directe submenu-URL, view-only, bestaande Garminrechten), manage.py check en migratiecheck slagen. Migratie 0145 lokaal toegepast. Geen aparte visuele browsercontrole; responsieve kaartgrid behouden.


6 november — dashboardnavigatie naar Planning > More verplaatst, inclusief New, Plans, Wishes voor atleten. Gerichte tests controleren coach-/atleetlinks, Under Dev-module, Garmin-toegang en TrackTimer/evaluatieflows. Twee oudere timer-dashboardasserties aangepast aan kaartlinks en nieuwe locatie. Coach-tools-only-uitzondering behouden. Geen visuele browsercontrole uitgevoerd.


6 november — coachkeuze naar Planning en Dashboard-terugknoppen verwijderd uit34 templates. 27 gerichte UnderDev/Garmin-tests, waaronder wisselen van actieve coach, weigering ontoegankelijke coach en controle op resterende dashboardanchors; manage.py check geslaagd. Bestaande dashboard-POST blijft achterwaarts compatibel. Geen visuele browsercontrole uitgevoerd.


6 november — twee Garmin-atleettegels verplaatst naar Planning, inclusief context en statusredirects na koppelen/intrekken. 27 gerichte GarminConnection/UnderDev-tests en manage.py check geslaagd; aanvullende uploadtegelregressie apart gecontroleerd. Geen visuele browsercontrole uitgevoerd.


6 november — hoofdpagina /planning/ heet nu Mila Planner (paginakop en browsertitel). Evaluations heeft een Back-knop naar deze hoofdpagina. Bestaande terugknoppen naar planning_overview met label Planner/Planning/Back to Planning heten consequent Back; links naar specifieke planners en annuleerknoppen blijven ongewijzigd. Gerichte titel-/evaluatienavigatie-/module-/coachselectietests en manage.py check geslaagd.


6 november — vier navigatiecorrecties uitgevoerd: drie ontbrekende Back-knoppen, Garmin-atleetgroep Hardware onder More, tegellabel Athlete info voor coach/atleet. 29 gerichte GarminConnection/UnderDev-tests en één aanvullende navigatie-/rol-/labeltest geslaagd, plus manage.py check. Geen visuele browsercontrole uitgevoerd.


6 november — drie UI-namen en Start on Diary aangepast. LOGIN_REDIRECT_URL=/planning/; oude rootdashboardlink stuurt regulier door naar Mila Planner. Opt-in Diary-start en expliciete next-links behouden. Gerichte login-, navigatie-, Garmin- en startinstellingtests gecontroleerd; geen schemawijziging. Geen visuele browsercontrole uitgevoerd.


6 november — nieuwe labels Individual Plans/Improvements/Camps en consistente beginhoofdletters op statische tegeltitels ingevoerd. 30 gerichte UnderDev/Garmin-navigatietests en manage.py check geslaagd. Geen visuele browsercontrole uitgevoerd.


6 november — Standard Trainings-submenu en uniforme driekolomsindeling op hoofdpagina, compactere More-tegels. Acht gerichte navigatie-/rol-/standards-/gridtests en manage.py check geslaagd. Geen afzonderlijke visuele browsercontrole uitgevoerd.


6 november — More toont op desktop vier compacte tegels per rij (col-lg-3); overige categorieën behouden drie (col-lg-4). Middelgrote schermen twee en mobiel één. Gerichte grid-/navigatietest en manage.py check geslaagd.


6 november — compactere laptopweergave en More in één rij gerealiseerd. Acht gerichte navigatie/gridtests en manage.py check slagen. Synthetische volledige hoofdpagina gerenderd; visuele controle via in-app browser geblokkeerd door localhost-timeout, dus exacte schermpassing niet visueel bevestigd.


6 november — coachvolgorde rechts-naar-links ingesteld; Improvements voor Camps, Evaluations naar Coach Plannings, Staff Team Overview voor DCO, More opnieuw geordend. Acht bestaande gerichte navigatietests plus één aanvullende categorie-/volgordetest en manage.py check geslaagd. Geen visuele browsercontrole uitgevoerd.


6 november — atleettegels geordend volgens eigenaarslijst; losse Races-tegel weg. Tien gerichte navigatie-/rol-/volgordetests en manage.py check geslaagd, inclusief beperkte atleetrechten. Geen visuele browsercontrole uitgevoerd.


6 november — correctie leesrichting voor BEIDE rollen: alle opgegeven tegelvolgordes gelden van links naar rechts, eerst rij1 dan rij2. Omgekeerde flex-/gridrichting verwijderd; categorieën, lijsten en zichtbaarheid ongewijzigd. More blijft één rij op laptop/desktop. Tien gerichte tests en manage.py check geslaagd.


6 november — hoofdpagina: ondertitels van alle tegels verwijderd voor coach/atleet; alleen titels en bestaande iconen blijven. Desktoptegels verhoogd80→96px, More64→76px; compacte laptopvariant64→76px en More56→64px. Indeling, volgorde, rechten en bestemmingen behouden. Tien gerichte navigatie-/volgordetests en manage.py check geslaagd; geen visuele browsercontrole.


6 november — More inklapbaar met live New-telling (afgelopen14 dagen) toegevoegd. Elf gerichte tests en manage.py check slagen, inclusief gelijke telling voor coach/atleet en bestaande New-pagina, uitsluiting oud item en standaard dicht. Geen visuele browsercontrole uitgevoerd.


6 november — tegelnamen hoofdpagina vergroot naar uniforme1.6rem (ook More en compacte laptopvariant). Alle tegels centreren inhoud verticaal; lange titels mogen omlopen. More/compacte tegels minimaal80px om twee tekstregels te passen. Bestaande iconen/volgorde behouden. Elf gerichte tests en manage.py check geslaagd; geen visuele browsercontrole.


6 november — dezelfde rode New-teller staat zowel naast More als rechtsboven op de New, Plans, Wishes-tegel. Bij atleten staat die tegel nu ook als eerste links, vóór Hardware. Teller blijft gebaseerd op New-items afgelopen14 dagen. Elf gerichte tests en manage.py check geslaagd.


6 november — Django Admin-tegel verplaatst van oud dashboard naar More op Mila Planner. Alleen zichtbaar voor het ingelogde coach-adminaccount (bestaande productbeheerdercontrole), onafhankelijk van actieve coachselectie. Bestaande Django-adminrechten behouden. Twaalf gerichte tests en manage.py check geslaagd.


6 november — ontbrekende mobiele ALT-weekpillen toegevoegd (geen berekeningswijziging). Gerichte weektotalenregressie controleert ALT Z2 10 min zichtbaar en niet-uitgevoerde ALT Z1 30 min afwezig. manage.py check geslaagd. Geen visuele browsercontrole uitgevoerd.


6 november — loginvelden en knop vergroot, extra groot op mobiel. Responsieve viewport, zichtbare labels, autofill en foutfeedback toegevoegd aan bestaande loginflow. Tien login-/throttle-/startpagetests en manage.py check geslaagd. Geen visuele browsercontrole uitgevoerd.


6 november — ALT-minuten toegevoegd aan Diary-sessieheaders met A en zonekleurpillen, inclusief AM/PM en mobiel. Twintig gerichte WatchPlan-/week-/sessietotaaltests en manage.py check slagen. Geen visuele browsercontrole uitgevoerd.


6 november - C/D openingsrep: AI-opdracht benadrukt structuur voor zones en 2x8x500m met langere setpauze. Meetcontrole weigert een passende openingsrep in WU en gebruikt bestaande AI-herstelpoging; geen lokale repgroepering. 97 gerichte tests en manage.py check geslaagd; daarna alle 24 AI-structuurtests opnieuw geslaagd inclusief gemockte tweestapsherbeoordeling naar 2x8x500m p60 sp208 en echte langere/langzamere WU als tegenvoorbeelden. Live AI-uitkomst en Render-deploy nog niet bevestigd.


6 november — Basis-only probleem veroorzaakt door ontbrekende change-submit op Basis-checkbox, hersteld. Basis - All toegevoegd met aparte interne plansoort, behoud van coach-/atleetrechten en view-only zonder GET-write. 28 YearPlanner-tests en twee TrainerPlanningList-tests geslaagd; aanvullende Basis-All-regressie omvat periodisering en whereabouts. Bestaande achterhaalde Season planning-ondertitelassertie naar huidige Year Planner-tegel aangepast. Check/migratiecheck geslaagd. Geen live browsercontrole uitgevoerd.


6 november — MID/LONG-basis zichtbaar via multiselect onder Group=All; niet beperkt tot één huidige groepsfilter. Regressie test drie basisrijen zonder atleten, losse MID-selectie, navigatieparameters en uitsluiting vreemd coachplan. 29 YearPlanner-tests en manage.py check gecontroleerd. Geen migratie nodig.


6 november - Garmin C/D Suggest: compact invoerblok links van Use AM/PM toetst een numerieke structuur aan originele laps van de gekozen activiteit. Alleen gevalideerde matching targets/reps/sets vervangen de preview; afwijzing bewaart huidige training. Atleetrespons verwijdert diagnostische redenen/modelnaam/analysenotities server-side; coach behoudt details. Bestaande AI-toestemming en confidencegrens blijven vereist. 99 gerichte Django-tests, drie JS-controles (preview, Alternative en Suggest), manage.py check en diff-check geslaagd. Geen migratie. Responsive ombrekende actieregel behouden en begrensd tot beschikbare breedte; geen visuele browsertest of live AI-service-uitkomst bevestigd.


6 november - Hardware acces: Polar Integration, Garmin uploads en Garmin Connected Athletes hebben bovenaan Back naar het coachhardwareoverzicht. Garmin uploads voor atleten gaat terug naar hun eigen Planning > Hardware. Kopregels kunnen omlopen op mobiel. 23 GarminConnection-tests en manage.py check geslaagd; aanvullende gerichte teruglinkcontrole voor alle drie coachpagina's toegevoegd.


6 november - Garmin C/D-popup laadfout na Suggest: renderTypeAResults verwees naar aycCoachUser uit een andere afgesloten scriptfunctie. Coachvlag nu binnen de renderer uit templatecontext gezet. JS-regressies draaien zonder kunstmatige externe coachvariabele, voor coach en atleet, C en D. Geen API-/meet-/rechtenwijziging.


6 november - C/D verouderde pending-status: bij interactie blijft de meetpreview bewust behouden, maar voltooide analyse actualiseerde alleen het bovenste bericht. Nu krijgt elke zichtbare pending-status ook Analysis ready met Show analysis; bij laadfout verandert elke status naar niet-beschikbaar. Geen invoer/keuze automatisch vervangen. Uitgebreide JS-previewtest dekt C/D, interactie, succes en fout; alle drie JS-controles en manage.py check slagen. Dit lost misleidende status op, niet bewezen servicelatentie.


6 november - Year Planner basisvinkjes: change-handlers stonden per ongeluk binnen de change-handler van Group. Nu worden Basis-All en afzonderlijke programmagroepen direct bij paginaladen gekoppeld: aan/uit verstuurt meteen de selectie, zonder eerst Group te wijzigen. Atleetselectie blijft intact; groepswissel voegt geen dubbele handlers toe. JS-regressie voert werkelijke handlers uit voor herhaald aan/uit en groepswissel.


6 november - Garmin C/D Chat vervangt Suggest-invoer: vrije gesprekstekst en tijdelijke historie per activiteit; CSRF-beveiligde POST, bestaande toestemming, originele lapfeiten en harde meting-/confidencecontrole. Unsupported/vraag geeft alleen tekst en behoudt preview. Chat ondersteunt exacte nominale190m zonder gemeten afstand/tijd te wijzigen. 67 gerichte Django-tests en manage.py check geslaagd; drie JS-controles slagen, inclusief C/D-chat-POST/preview/afwijzing/coachdiagnostiek. Geen migratie. Live AI-kwaliteit en visuele browsercontrole nog niet bevestigd.


6 november - beperkte C/D-chatcorrectie voor bestaande doelafstanden toegevoegd. Nieuwe helper watch_distance_edit laat AI een numerieke correctie voorstellen en controleert elke bestaande rep, zonder nieuwe lapindeling. Synthetische screenshotmetingen6 langere/6 kortere reps testen behoud150m en alle metingen,185m-correctie, vervolgstap190m, ongeldige afstand/membership/ambigue groep. 77 gerichte Django-tests en check geslaagd; na laatste guards drie helpertests, JS-chatcontrole en check opnieuw geslaagd. Geen migratie/UI-wijziging. Live AI-uitkomst niet bevestigd.


6 november — alle zes voorgestelde Year Planner-layoutverbeteringen samen geïmplementeerd, bedoeld als één terugdraaibare commit. Dertig YearPlanner-tests en manage.py check geslaagd; nieuwe regressie controleert maandspannen/aantallen/selektiepanelen en behoudt bestaande bewerk-/rechtenchecks. JavaScript-test controleert Selection-persistentie met/zonder browseropslag en kalenderhoogte bij390/1366px. Geen visuele browsercontrole uitgevoerd; eerdere browserpreview kon localhost niet bereiken.


6 november — Year Planner selectie-uitlijning en open/dicht-flits opgelost. Gemeenschappelijke Group-filter boven Basis/Athletes/Coaches en consistente kop-/lijst-/checkboxmaten. Openstand in eerste HTML-render, met hidden formveld en navigatieparameter plus server-sessie; clientcode wijzigt de openstand niet meer bij laden. 31 YearPlanner-tests, JS-tests voor stabiele initiële weergave/formulier/navigatie en mobiel/laptophoogte en manage.py check gecontroleerd. Geen visuele browsercontrole uitgevoerd.


6 november — Year Planner Race Calendar lichtblauw #EFF6FF met tekst/rand #245A91; Camps lichtgroen #EFF8F1 met tekst/rand #28663D. Donkerdere hover en passende focusrand. Beide knoppen auto-breedte, compact38px hoog met6px afronding, passend bij Back. Tekstkleur blijft leesbaar bij teambranding. Gerichte YearPlanner-tests en manage.py check geslaagd.


7 november — Recente slaapduur-extremen krijgen afzonderlijke groene/rode kleurmarkeringen in Staff Team Overview. Geen migratie nodig.
Validatie: 11 gerichte Staff Team Overview/vitals-tests en manage.py check geslaagd. Brede PlanningOverviewTests bevat daarnaast vijf fouten bij eerder gewijzigde plannerteksten/navigatie; niet onderdeel van deze slaapkleurwijziging. Mobiele tabelstructuur behouden; geen visuele browsercontrole uitgevoerd.


7 november — Daily vitals gebruikt een daggrens om 08:00 lokale applicatietijd. Vóór 08:00 eindigt het veertiendaagse venster gisteren; ook de slaapkleur-recente dagen schuiven mee. Alleen de laagste en hoogste waarden krijgen kleur; gemiddelden blijven neutraal. Overige overzichtsdatums blijven ongewijzigd.
Validatie daggrens: 12 gerichte tests geslaagd, inclusief 07:59:59 versus 08:00, venstergrenzen en kleur uitsluitend op slaapextremen; manage.py check geslaagd.


7 november — Extremumkleuren gelden voor alle vier Daily vitals. Sleep length, Sleep quality en HRV: laagste rood, hoogste groen. Morning HR: laagste groen, hoogste rood. Vandaag donker, één/twee dagen terug licht; oudere/volledig gelijke waarden neutraal, meest recente datum bij gedeeld extremum. Daggrens 08:00 en minimum drie waarden blijven gelden. Alleen range-eindpunten gekleurd, met datumtooltip; gemiddelden/NA en rechten ongewijzigd.
Validatie: 13 gerichte tests geslaagd; na leesbare tooltiplabels de drie extremum/daggrenstests opnieuw geslaagd. manage.py check en diffcontrole geslaagd. Geen migratie; mobiele tabelstructuur behouden.


7 november - Garmin C/D ondersteunt een doorlopend Z1-blok met korte slotversnellingen in Main. Test met zestien lapmetingen uit de casus geeft 10000 m Z1 + 3x100 m Z5 p85, gemeten herstel 95/74 s en reptijden 19/18/18 s. De korte overgang van 3,48 m in 1 s blijft onderdeel van de duurloop. Gemeten preview en automatische analyse herkennen dit direct. De chat wordt getest met een gemockt AI-antwoord. Live AI-uitkomst en Render-uitrol zijn nog niet bevestigd.


7 november - Garmin C/D vat herhaalde gemengde afstanden samen en kan het klokje voor bestaande losse onderdelen herstellen bij afwijkende zones. Synthetische regressie 2x(1700 m - 1200 m - 850 m) met wisselende zones controleert beide endpoints, alle zes klokregels en afwijzing bij een ontbrekende bronlap. Losse onderdelen met één herhaling worden in het dagdeel chronologisch aan precies één klokregel gekoppeld en compact weergegeven als `1700m - 5:51 - 3:26/km`, zonder misleidende pijlranges. De productieactiviteit is niet geïnspecteerd.


7 november - Een expliciete tijdsopdracht in de Garmin C/D-chat, zoals `4*8'`, `4×8 min` of `4 x 8 minuten`, selecteert direct de gevalideerde tijdvariant. De afstand/tijd-keuze blijft alleen zichtbaar wanneer de laatste gebruikersopdracht de eenheid niet vastlegt. De gemeten laps en validatie blijven leidend. Validatie: 66 gerichte Watch-alternatieven-, AI-structuur- en Garmin C-pushtests plus `manage.py check` geslaagd.


7 november - Niet-hardloopactiviteiten met bekende sport en duur behouden nu Use/Add AM/PM wanneer gemiddelde HR + 10 niet exact in één ingestelde zone valt. De Alternative blijft dan bijvoorbeeld `Pilates 27'`, zonder verzonnen zone en met de bestaande uitleg over de zone-instellingen. C/D, AM/PM en zowel vervangen als toevoegen zijn gericht getest; `manage.py check` geslaagd.


7 november - Garmin C/D kiest bij één intervalreeks met werkblokken strak rond hetzelfde hele aantal minuten standaard Time. De screenshotreeks van vier werkblokken rond 8:00 wordt daardoor direct `4×8'`; Distance blijft als tweede handmatige keuze beschikbaar. Meerdere verschillende afstandsgroepen behouden Distance als standaard. Validatie: 66 gerichte Watch-/AI-/Garmin-tests, drie JavaScript-preview-/Chat-/Alternative-tests en `manage.py check` geslaagd.


7 november - Vervolgfix voor expliciete Garmin Chat-tijdopdrachten: `4*8'` gaat niet meer eerst naar de AI. De lokaal herkende tijdvariant moet exact vier herhalingen van acht minuten bevatten en wordt dan direct gekozen; verkeerd aantal/duur blijft afgewezen. Exacte regressie met de productiecasus 8:00/8:01/8:00/8:01 en drie herstelrondes slaagt voor C en D, ook zonder AI-toestemming. Totaal 67 gerichte tests, twee JavaScripttests en `manage.py check` geslaagd.


7 november - Garmin Activity Details zonder afstand bewaren nu tijdslaps en lap-HR voor niet-hardloopactiviteiten. C/D tonen deze met afstand/tempo `NA`. Een regressie van exact 83 minuten (10' voorblok, 6×8' met p180, 10' nablok) levert voor beide modellen `Elliptical 6×8' p180` en alle dertien lapregels. Bestaande afstandsactiviteiten en batches met onbekende sport blijven gescheiden. 36 Garmin-tests, Alternative-JavaScripttest en `manage.py check` geslaagd. Eerder ontvangen afstandloze activiteiten moeten opnieuw als Activity Details worden aangeleverd omdat hun lapduren destijds niet zijn bewaard.


7 november - Coach Athlete Info slaat de voormalige atletentabel over en opent direct de alfabetisch eerste toegankelijke atleet. Athlete input heeft nu een alfabetische selector die de actieve tab behoudt, plus New athlete en Back; na aanmaken opent het nieuwe profiel. De selector is beperkt tot de actieve coachweergave en ontbreekt volledig in persoonlijke Athlete settings. Tien gerichte Athlete Input-tests en `manage.py check` geslaagd; bestaande brede PlanningOverview-suite bevat ongerelateerde verouderde verwachtingen rond `/` en tegelteksten.


7 november - Garmin C/D herkent gemengde sets bij GPS-afwijking (1156,79 m hoort bij 1200 m) en laat een voorafgaande wandelovergang van 649,31 m buiten de werkset. Expliciete chatnotatie gebruikt dezelfde meetcontrole. Regressie dekt beide routes, gemeten kloktijd 265 s en afwijzing van 1350 m. Laatste niet-zichtbare laps zijn synthetisch. 125 gerichte tests en manage.py check geslaagd.


8 november — De Main-weergave voor 5 november AM is getest met 2×3600 m, 1×3000 m en 1×1000 m. De bijbehorende tijden en tempos zijn 12:18 / 3:26, 10:14 / 3:26 en 3:01 / 3:01 per km. De segmentlabels gebruiken alleen de passende gemeten klokregels.


9 november — Garmin C/D groepeert 7:59, 8:00 en 8:01 als 3x8 minuten met p61 en behoudt 9:49 als apart slotblok. De chat accepteert 10 minuten of 2100 m als passende notatie voor dat slotblok. Regressie op de zeven bronlaps controleert beide modellen, de klok en onpassende voorstellen.


9 november — Add AM/PM voor looptraining in Athlete Diary. Tests dekken behoud van Alternative bij directe en overgeerfde training, import van gemeten reps, actieknoppen en de ombrekende actieregel.


10 november — Garmin C/D test met 31 lapmetingen voor 3x50 m en 3x(200m-180m-140m). Volledige chatsuggestie met 200m-190m-150m passeert de meetcontrole, met behoud van de gemeten 140,87 m en 22 s voor lap 16. Een onpassend doel van 200 m voor de derde rep wordt afgewezen.


10 november — Garmin Main-scheiding voor strides gevolgd door gemengde sets hersteld. Regressie voor C/D controleert de oude tekst, de // in het formulier, losse zonekleuren en afstanden van 150 en 1560 m bij opslaan. 147 gerichte tests en manage.py check geslaagd.


11 november — Tempovermelding bij 3x10 minuten gecorrigeerd. Test met vijf aangeleverde laps geeft 4:39-->4:31 min/km en kloktijden600/601/607s voor C en D, ook voor eerder opgeslagen loads zonder repmarkeringen.


11 november — Chatsuggestie voor 1650m//1600m//8*500m geaccepteerd op basis van dertien lapmetingen, met herstelcontext uit de expliciete suggestie. Ook2*1625m//8*500m past. Kloktest dekt tien volledige werkblokken en behoud van alle bronmetingen in C en D. Voorstel met negen500m-reps wordt afgewezen.
12 november — Add AM/PM voor Garmin C/D is cumulatief voor Alternative: iedere toegevoegde activiteit wordt een afzonderlijk ALT-segment in hetzelfde dagdeel. Use AM/PM blijft de gekozen dagdeeltraining vervangen. Regressie dekt Strength Training 61' Z1 plus Elliptical 30' Z1 als twee segmenten, inclusief duur en zone, en behoud van bestaande/gedeelde segmenten en Watch-snapshot.


13 november — Chat kan een no wu-verzoek verwerken met losse Main-blokken voor de herhalingen. Testvoorstel verdeelt de beginlaps als 700m,850m en1150m met afzonderlijk herstel, gevolgd door2x600m en4x150m. De laatste twee150m-reps van de fixture zijn synthetisch. Mockcontrole dekt afwijzen van resterende WU en een geldige AI-herstelpoging. Automatische groepsvoorwaarden zijn behouden. Coach krijgt een Z2-WU-waarschuwing. Live AI-uitkomst nog niet bevestigd.


14 november — Eerste fundament voor `Update x hours`: Staff Team Overview bevat nu een staff-only Log-tab met een exacte, ongefilterde 24-uursweergave. Nieuwe evaluaties, vitals, weekrapporten, dagcomments, Garmin-ontvangsten, wedstrijdselecties en whereabouts worden append-only als atleetgebeurtenis geregistreerd. Alleen de actieve eigen/gedeelde coachweergave is zichtbaar; bestaande privacyfilters voor trainingsevaluaties, weekrapporten en vitals blijven gelden. Geen retroactieve historie. Vijf gerichte registratie-, tijdsgrens-, deeltoegang-, privacy- en staff-only-tests plus `manage.py check` slagen. Migratie 0155 voegt de gebeurtenissenregistratie toe. Visuele productiecontrole volgt na deploy.


3 december 2026 - Garmin E accepteert expliciete gemengde herhaalnotatie met zones binnen de haakjes. Chronologische labels onderscheiden identieke afstanden via de eerste bronlap; het bestaande patroon krijgt direct een gecontroleerde preview zonder modelomweg of eis van langere seriepauze. Regressie gebruikt alle 18 screenshotlaps voor 2x(3000 Z2-2000 Z2-1000 Z3), bewaart meters/seconden/lapzones/herstel en wijst verkeerde volgorde, aantallen en ambigue deelreeksen af. Endpointtest controleert directe preview-update en geen modelaanroep bij bestaande gecontroleerde reps. 103 gerichte Garmin E/WatchPlan-tests en manage.py check geslaagd. Geen migratie of wijziging aan C/D; geen visuele browsercontrole of live AI-uitkomst bevestigd.


3 december 2026 - Garmin E-duurloopzonetelling: bij één doorlopende Main zonder herstel classificeert HR/Auto iedere bronlap afzonderlijk; de End HR van het hele blok kleurt niet meer alle kilometers. Regressie op de acht zichtbare screenshotafstanden en laptijden met synthetische HR-samples die de getoonde lap-eindhartslagen reproduceren geeft Z1 5006,45m en Z2 2706,02m. Test controleert Diary-loads, behoud totaal/tempozones bij pace of ontbrekende HR en behoud volledige-repzone bij intervaltraining. Geen migratie. Eerdere opgeslagen trainingen moeten opnieuw via Use AM/PM worden geïmporteerd na deploy.
Validatie: 104 gerichte Garmin E/WatchPlan-tests en manage.py check geslaagd; geen live browsercontrole uitgevoerd.



3 december 2026 - Garmin F toegevoegd als aparte templateworkflow met vijf gebruikersvelden, directe bronrondetabel, AI uitsluitend voor mapping, handmatige correctie per segment/herstel en bronkleuren. Complete servercontrole en ondertekende import beschermen de onveranderde tekst. Coach-only opt-in standaard uit, gecontroleerd bij openen/koppelen/import. Watch/Plan, klok, Diary en kilometer-/zonetotalen herkennen watch_f. Migratie 0177 vereist. Gerichte Python- en JavaScript-regressies dekken bronbehoud, herhaalde gemengde blokken, ontbrekende/dubbele/verzonnen rondes, toestemming, coach/atleetrechten, manipulatie, gelijke segmentteksten en verouderde AI-responsen. Live AI en visuele iPad-controle nog niet bevestigd.

F-validatie: 190 gezamenlijke Python-regressies voor F/E/WatchPlan/C/D/Connections geslaagd, plus F-JavaScript-controles. Bestaande JavaScript-test `checkEAutomaticAnalysis` in tests_garmin_suggestion.js faalt ook op de ongewijzigde HEAD (Combine-enabled verwachting); niet aangepast in deze F-wijziging. manage.py check en migratieconsistentie slagen. Migratie 0177 lokaal toegepast. De eerste commitpoging stuitte op schrijfrechten in .git. De live uitrol is niet bevestigd.

15 december 2026 — Garmin-bronvermelding bij activiteiten, FIT, gemeten sessies en Model F. Migratie 0187 bewaart de gerapporteerde toestelnaam. Bekende oudere F-bronnen kunnen via de opgeslagen opnamestart worden getoond. 214 gerichte tests, Model F JavaScript-controles, Django check en migratiecontrole geslaagd. De productie-uitrol en de oorzaak van de Garmin-pushstoring staan los van deze wijziging.


Missing schedule reminder is toegevoegd in Coach Settings en op coachpagina’s. Standaard wordt alleen morgen gecontroleerd. De bevestigingen worden in de database bewaard (migratie 0195) en gedeeld met bevoegde meekijkende coaches. De controle gebruikt de instelling van de actieve coachweergave.

Model F Speed/HR-zonebepaling gecorrigeerd voor automatisch voorgestelde Main-blokken en expliciete wissels van zonebasis. Heropening toont de juiste stand; oudere automatische previews worden opnieuw uit de bijbehorende gemeten rondes geclassificeerd. De hardloop-HR-reader verwerkt Z0 en expliciete Z1-bereiken.
