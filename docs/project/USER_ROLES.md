# Gebruikersrollen en toegang

- De LLG-kleurkeuze volgt de actieve coach. Alleen de coach zelf kan deze wijzigen. In View as blijft de keuze alleen-lezen. Atleten volgen de keuze van hun eigen LLG-coach.

- De atleet kan de eigen Cycling FTP bewerken onder General → Training defaults. Trainers met bewerkrechten kunnen dit bij toegankelijke profielen. Model F gebruikt uitsluitend de FTP en metingen van de geselecteerde toegankelijke atleet.

Alleen de eigenaar van het atleetprofiel kan Athlete data openen. View as geeft geen toegang, ook niet met bewerkrechten. Verwijdering van een gekoppeld account vereist daarnaast auth.delete_user. Een onduidelijke naamkoppeling, beschermde login of risico op meeverwijderen van schema’s of gegevens van andere atleten blokkeert de verwijdering. Controleer bij een blokkade de accountgegevens en rechten met een beheerder.

- De individuele Vitals-pagina in Stats volgt de bestaande Daily vitals-instelling en zichtbaarheid per coach. Een atleet kan uitsluitend de eigen vitals zien.

- Stats is een gewone coach-View, onafhankelijk van Under Dev. Het coachoverzicht volgt de bestaande actieve coachfilter. Elke atleet kan de eigen grafiek via de Stats-tegel openen, ongeacht openstaande evaluaties. Atleten hebben geen toegang tot het teamoverzicht of andermans grafiek.

- De mySASY-diagnostiek is uitsluitend zichtbaar voor coaches met toegang tot de betreffende atleet en diens vitals. GET leest de gecachte, ontdane API-respons. Expliciet ophalen gebruikt POST met CSRF en volgt de bestaande blokkade voor een actieve view-only coachweergave. Atleten krijgen het testvak en de diagnostische JSON niet, ook niet via de directe coachroute. Ontkoppelen, uitschakelen of opnieuw koppelen verwijdert de vorige testgegevens.

- mySASY: alleen een eigen ingelogd atleetaccount met expliciete coachtoestemming kan verbinden, bevestigen, verversen en ontkoppelen. Een meegestuurde atleet-ID wordt nooit gebruikt. Coaches zien uitsluitend de opgeslagen metingen van atleten in hun actieve toegankelijke coachweergave; de bestaande vitals-deelmatrix blijft gelden. Ook een coach met bewerkrecht kan geen extern account voor een atleet koppelen. Uitschakelen door de coach verwijdert verbinding, metingen en lopende koppelpogingen; de atleet kan de coachschakelaar niet zelf aanzetten.

- COROS coachtoestemming plus de eigen accountkoppeling activeert ook de automatische FIT-import; uitschakelen of ontkoppelen stopt verdere import. De coach ziet bij Connections de importstatus van toegankelijke atleten, zonder tokens of downloadlinks.

- COROS MCP wordt uitsluitend vanuit het eigen atleetaccount gekoppeld en getest. Trainers kunnen geen account namens een atleet koppelen en hebben geen toegang tot de tijdelijke MCP-preview. Elke atleet geeft afzonderlijk toestemming.
- Alleen de eigen COROS-atleet kan op Hardware in de COROS-kaart de afzonderlijke FIT-AI-toestemming geven of intrekken. De coach kan de status niet namens de atleet wijzigen. Dit recht vereist `Allow COROS connection`, maar niet `Allow Garmin FIT uploads`.
- De coach bepaalt per atleet `Allow COROS connection` in Athlete Settings > General > Connections (standaard uit). De atleet kan dit recht niet wijzigen. De coach ziet daar Connected/Not connected; uitschakelen verwijdert lokaal de verbinding en blokkeert alle MCP-acties.

- De Garmin-E-knop is beschikbaar voor iedere toegankelijke atleet. AI-aanvragen vereisen de bestaande afzonderlijke Garmin- of FIT-AI-toestemming, afhankelijk van de bron. Gesprekken zijn per ingelogde gebruiker en opname gescheiden. Een atleet kan alleen de eigen opname bespreken. Use/Add behoudt de bestaande bewerkrechten.

De Athlete Diary-weergave `Simple` is uitsluitend voor staf. Een atleet krijgt de schakelaar niet en kan de stand ook niet via een URL-parameter activeren.

Bijgewerkt: 12 oktober 2026.

## Trainer

- Trainers kunnen Athlete Diary tijdelijk op `Simple` zetten om per sessie uitsluitend kilometer-/Alternative-totalen en evaluaties te bekijken.

- Voor Honoré Hoedts `Evaluatie seizoen 2025-2026` kunnen de eigenaar en gedelegeerde edit-coaches per antwoordregel `Coach comment` en `Plan` invullen. View-only coaches en de betreffende atleet kunnen de velden alleen lezen; een atleet ziet uitsluitend de coachvelden bij de eigen antwoorden en kan ze niet wijzigen.
- Coaches wijzigen het gedeelde Race Type van eigen/toegankelijke wedstrijden met editrechten; atleten kunnen het racetype alleen lezen.
Een trainer is doorgaans staff- of superuser en kan:

- atleten en groepen beheren;
- zones, PR's, doel-PR's, ideale week en WU/CD-instellingen beheren;
- basis- en trainerplanningen maken;
- de Flex Planner, DCO en opgeslagen trainingen gebruiken;
- wedstrijden en wedstrijdafstanden beheren;
- standaard krachtprogramma's beheren;
- rapportages en zichtbaarheid per atleet instellen;
- in Coach Settings `Pain in training evaluations` beheren. Deze instelling is standaard aan en geldt voor de atleten van die coach, ook wanneer een bevoegde gedelegeerde trainer namens die coach werkt;
- in Staff Team Overview Information Quality het percentage geëvalueerde trainingen zien over de laatste tien kalenderdagen (inclusief vandaag; AM vanaf 12:00 en PM vanaf 21:00). Hover toont open en geëvalueerde aantallen; bij nul trainingen staat `NA`. De weergave toont ook het percentage ingevulde waarden van de vier dagelijkse vitals over die tien dagen, mits de trainer vitals mag inzien. Bij ontbrekende rechten worden vitalsgegevens niet getoond;
- voor een geselecteerde atleet vitals en training reports vastleggen, ook wanneer een trainer vooruit werkt;
- in de AYC tussen toegankelijke atleten schakelen;
- in Athlete Input via één alfabetische selector tussen atleten van de actieve coachweergave navigeren; de selectie blijft beperkt tot atleten die de trainer daar mag zien;
- Year Planner-training phases en whereabouts beheren, inclusief bulktoepassing op geselecteerde atleten;
- coach-whereabouts in de Year Planner bekijken en beheren voor zichzelf en coaches waarvoor toegang is verleend; deze uitzondering geldt uitsluitend voor coach-whereabouts, niet voor andere gegevens van een view-only coach;
- evaluatievragenlijsten maken, titel/actieve status/doelgroep (alle eigen atleten of geselecteerde losse atleten) aanpassen en ingevulde antwoorden bekijken; als kopieerbron zijn eigen formulieren en formulieren van coaches met expliciete editrechten toegestaan, zonder antwoorden of wijzigingen aan het origineel;
- Focus Points and Desired Improvements openen wanneer dit in Coach Settings is ingeschakeld; alleen eigen atleten of atleten van de actieve coachweergave zijn beschikbaar. Eigen coaches en gedelegeerde coaches met editrechten kunnen commentaar toevoegen/wijzigen en een Excel-import doen die uitsluitend hun eigen comments vervangt voor bereikbare atleten met niet-lege cellen; view-only toegang kan het overzicht alleen lezen. Commentaar blijft per coach herkenbaar;
- stats, Polar en Django Admin openen waar beschikbaar.
- Per atleet de coach-only instelling `Allow Garmin FIT uploads` beheren; alleen geselecteerde atleten verschijnen in Garmin uploads en alleen de coach kan daar bestanden uploaden.
- Per atleet de coach-only instelling `Allow Oura connection` beheren. Alleen met deze toestemming verschijnt de Oura-tegel onder `More > Hardware` en kan de atleet koppelen; uitschakelen trekt de token in waar mogelijk en verwijdert de lokaal opgeslagen koppeling.
- Per atleet de coach-only instelling `Allow Polar access` beheren. Deze staat standaard uit en is nodig om de Polar-tegel onder Planning → Hardware, Polar A/B-knoppen en Polar-pagina's/API's voor de atleet beschikbaar te maken; coaches behouden toegang.
- In de AYC `Garmin C` gebruiken voor Garmin FIT-laps van de geselecteerde, toegankelijke atleet. De server beperkt activiteiten tot die atleet en datum; de planning wordt pas na expliciete keuze voor AM of PM aangepast. `Polar A` en `Polar B` zijn de namen van de Polar-modellen.

Een trainer ziet standaard alleen de eigen gegevens. Als via `CoachAccess` toegang tot een andere trainer is gegeven, kiest de trainer op het dashboard expliciet als welke coach hij kijkt. Die keuze toont uitsluitend gegevens van die gekozen coach en mengt ze niet met de eigen atleten, plannen, wedstrijden of templates. Gedeelde toegang is standaard view-only; alleen wanneer `can_edit` aan staat mag de meekijkende trainer wijzigingen opslaan. Deze toegang is niet transitief: als trainer A trainer B mag zien en B trainer C mag zien, dan ziet A trainer C niet. Historische atleten zonder owner horen via datamigratie aan de juiste trainer te worden gekoppeld, niet via een brede zichtbaarheidsexceptie.

In Athlete settings > Base Planning zijn zowel de atleetkeuze als `Copy van...` beperkt tot atleten van de coach die op dat moment wordt bekeken. Dezelfde beperking wordt bij het kopieerverzoek server-side afgedwongen.

De trainer en atleet kunnen in Athlete settings > General de persoonlijke opties `See session km` en `See session zones` aan- of uitzetten. `See session zones` start in dezelfde stand als `See session km`.

De trainer en atleet kunnen in Athlete Info > Training defaults ook de persoonlijke `Alternative HR correction (Alternative → Running)` instellen. Deze staat standaard op +10 bpm, mag niet negatief zijn en wordt gebruikt om de gemeten gemiddelde HR van Garmin-alternatieve trainingen naar de persoonlijke hardloop-HR-zones te vertalen.

De trainer kan daarnaast in Coach Settings > Planning de coachbrede optie `See session km` beheren voor Flex Planner en DCO Training. Deze instelling verandert de persoonlijke AYC-keuze van atleten niet.

De trainer kan in Athlete settings per atleet de `P(ause)mode` instellen. Zonder afwijkende keuze volgt de atleet de coachinstelling; de atleet ziet en wijzigt deze coach-only instelling niet.

De trainer kan in Athlete settings per atleet `See desired improvement points` inschakelen. De atleet krijgt dan toegang tot het eigen overzicht met focuspunten en kan alleen de kolom `Comments athletes` invullen. De coach kan boven de kolom `Plan` per atleet `Show to athlete` aanzetten; zolang die uitstaat ziet de atleet alleen Focus point en `Comments athletes`, en bij inschakeling ook Prio, Plan en Progress. Plan en Progress zijn gedeelde velden die bevoegde trainers onderling overschrijven; bij de atleet worden geen trainers of initialen getoond. De coachcommentaren blijven uitsluitend zichtbaar voor coaches. Coaches zien de athlete-comments in hun volledige overzicht.

De atleet en de coach kunnen in Athlete settings > General per atleet `Start op AYC` aan- of uitzetten. Standaard staat deze persoonlijke startvoorkeur uit. Als die aanstaat opent de atleet na inloggen de eigen AYC; een expliciete loginbestemming blijft voorgaan. De voorkeur geldt niet voor trainers, ook niet wanneer een trainer meerdere atleten beheert.

Iedere gebruiker kan eigen actieve wishes indienen en bewerken. Alleen de productbeheerder kan wishes van andere gebruikers bewerken; overige gebruikers kunnen die alleen bekijken en liken.

## Atleet

De atleet kan in de eigen Athlete Settings automatische Oura-vitals aan/uit zetten; bevoegde edit-coaches kunnen dit eveneens. Dit verleent geen Oura-koppelrecht: de coach-only Allow Oura connection en de OAuth-toestemming blijven vereist. Alleen het eigen ingelogde atleetapparaat kan de opgeslagen tijdzone bijwerken. De achtergrondimport schrijft uitsluitend eigen lege vitals en telt niet als interactief MiLa-gebruik.

Een persoonlijk trainingsplan op naam van het atleetaccount maakt dat account in de AYC niet tot trainer; de eigen AYC en de beperkingen voor toekomstige trainingen blijven gelden.

Een atleetaccount is aan één `Athlete` gekoppeld. Een atleet kan uitsluitend zien en gebruiken:

- de eigen AYC;
- de eigen Athlete settings;
- de eigen wedstrijdselectie;
- de Race Calendar, waarin de atleet wedstrijden en nieuwe afstanden voor de kalender van de eigen trainer kan toevoegen en uitsluitend de eigen wedstrijdvinkjes en het gedeelde doelwedstrijdvinkje kan aanpassen; bestaande afstanden verwijderen blijft trainer-only;
- het eigen dashboard en Planning-overzicht als toegangspunten;
- actieve evaluatievragenlijsten invullen wanneer de atleet expliciet tot de doelgroep behoort, en uitsluitend de eigen antwoorden terugzien. Bestaande vragenlijsten die eerder aan groepen gekoppeld waren blijven voor die atleten beschikbaar totdat de doelgroep wordt aangepast. Als de doelgroep later wordt aangepast, blijven reeds ingediende antwoorden voor de trainer bewaard, maar kan een uitgesloten atleet de vragenlijst niet meer openen;
- de eigen Year Planner bekijken wanneer de trainer Training en/of Whereabouts daarvoor heeft ingeschakeld. Met Whereabouts-toegang kan de atleet de eigen gewone whereabouts toevoegen, wijzigen en verwijderen; Camps blijven in de Year Planner alleen-lezen en zijn uitsluitend via de Camps-tegel te wijzigen;
- de eigen `Details Camps` bekijken en eigen aankomst-/vertrek- en reisgegevens aanpassen wanneer Whereabouts-toegang is ingeschakeld; deelnemers toevoegen of verwijderen en de kampnaam aanpassen blijft trainer-only (voor de kampnaam is edittoegang tot alle deelnemers nodig);
- een logoutknop die naar de loginpagina terugkeert.

Een atleet mag niet:

- tussen atleten schakelen;
- trainer-, flex- of basisplanning beheren;
- andere atleten bekijken;
- coachinstellingen, Admin, stats of beheerfuncties openen.
- Year Planner, evaluatievragenlijsten of antwoorden van andere atleten zien of wijzigen.

## Atleteninstellingen

Een atleet kan de eigen algemene gegevens, zones/PR's, ideale week en WU/CD-instellingen zien en waar toegestaan wijzigen. Algemene gegevens en zones kunnen worden opgeslagen terwijl PR's nog gedeeltelijk leeg zijn. Base Planning is standaard alleen-lezen. Als de trainer `Can change base planning` inschakelt, mag de atleet de eigen Base Planning wijzigen, inclusief een individuele training; groepskeuzes blijven beperkt tot groepen van de eigen trainer. De volgende trainerinstellingen blijven verborgen:

- hoeveel toekomstige weken zichtbaar zijn;
- rapportage- en zichtbaarheidsschakelaars;
- trainer- en groepstoewijzingen.
- de twee Year Planner-zichtbaarheidsschakelaars en overige rapportage-/zichtbaarheidsinstellingen.

## AYC-zichtbaarheid

- De trainer kan een atleet selecteren.
- De atleet ziet automatisch uitsluitend zichzelf.
- In de AYC kan een atleet standaard alleen trainingen van vandaag en eerdere dagen aanpassen; toekomstige trainingen en lege dagdelen zijn alleen door de coach te wijzigen. Met `Extended edit rights` mag de atleet ook toekomstige trainingen aanpassen en lege AM/PM-dagdelen vullen, en zijn op zichtbare dagen altijd beide trainingsevaluatievelden beschikbaar.
- De trainer bepaalt hoeveel toekomstige trainingsweken voor de atleet zichtbaar zijn.
- Wedstrijden mogen verder vooruit zichtbaar blijven dan trainingen.
- Rapporten en Daily vitals zijn alleen zichtbaar wanneer ze voor die atleet zijn ingeschakeld.
- Year Planner Training en Whereabouts hebben afzonderlijke trainerinstellingen per atleet. Training/periodisering blijft voor de atleet alleen-lezen. Met Whereabouts-toegang kan de atleet uitsluitend de eigen niet-Camp-ranges beheren; Camp-ranges worden alleen via Camps aangepast. Een atleet kan nooit de selectie van andere atleten zien.
- Atleten zien in de Year Planner uitsluitend hun eigen atletenrij en eigen whereabouts; coachrijen zijn alleen beschikbaar in de coachweergave.

## Beveiligingsregel

Vertrouw niet alleen op verborgen knoppen. Iedere view en mutatie moet server-side controleren of de gebruiker de betreffende atleet, planning of training mag zien of wijzigen.

Meeting requests zijn alleen door de gekoppelde atleet zelf aan te maken of te annuleren. De hoofdcoach ziet alleen aanvragen van atleten die aan hem/haar toebehoren; gedelegeerde trainers krijgen geen meeting-requestmeldingen.

## Polar-uitlezen en analysegrenzen

- Een atleet gebruikt de eigen koppeling; een trainer kiest een toegankelijke atleet. De A/B/C/D-uitleespagina sluit losse, ongerelateerde Polar-userkoppelingen uit de selectie uit.
- Een eigenaar/bevoegde trainer of de betreffende atleet mag de eigen Type D-HR-grenzen en Estimated-vlag opslaan. View-only coachtoegang geeft wel inzage/analyse maar geen recht om grenzen te bewaren.
- Een ongeldig atleetdoel wordt vóór opslag geweigerd. Een formulier met HR-waarden voor de vorige atleet wordt niet op de nieuw gekozen atleet toegepast.
- Het lezen of analyseren van Polar-data wijzigt geen planning of trainingsevaluatie.

## Garmin-toestemming

Alleen de eigenaar-trainer of een bevoegde edit-coach kan `Allow Garmin Connection` wijzigen. Atleten kunnen dit recht niet via een POST inschakelen. Alleen de gekoppelde atleet kan de eigen Garmin-verbinding autoriseren en AI-toestemming geven/intrekken; trainers kunnen dit niet namens een atleet doen. Alleen het eigen dashboard en de eigen instellingen tonen de intrekknop.

Een bevoegde coach mag op de Garmin-trainingslijst de Garmin User ID van de geselecteerde toegankelijke atleet lezen/kopiëren voor Summary Resender. Dit geeft geen toegang tot OAuth-tokens of de private appbrede ontvangst-URL; die URL blijft beheerder-only.

Bevoegde coaches zien in Information Quality het laatste geregistreerde interactieve MiLa-gebruik van hun toegankelijke atleten. Bekijken of bewerken door een coach verandert die atleetactiviteit niet. Atleetregistratie gebruikt dezelfde accountidentificatie als de eigen AYC; er wordt alleen een laatste tijdstip bewaard, geen volledig gedragslog.

Attend volgt de bestaande Race Calendar-rechten: bevoegde coaches bewerken hun toegankelijke atleten en een atleet uitsluitend zichzelf. Een ingestuurde andere atleet-ID verleent geen extra toegang.


Mob/Tech-foto’s volgen dezelfde trainingsbewerkrechten, inclusief bestaande AYC-datumgrenzen en extended edit rights. De downloadroute vereist login en een segment dat de foto daadwerkelijk bevat. Coaches zien foto’s uitsluitend uit eigen/toegankelijke plannen; atleten zien uitsluitend eigen overrides of gedeelde plannen die op hen zijn gericht/toegewezen. De privéroute geeft geen openbare opslag-URL en gebruikt private/no-store caching.


Foto’s in een persoonlijk trainingsslot volgen coachtoegang tot de betreffende atleet, ook als de eigenaar van het opslagplan verschilt. Alleen eigenaar zijn van zo’n opslagplan geeft geen toegang tot foto’s van een ontoegankelijke atleet. Gedeelde trainingsfoto’s blijven de plantoegang volgen.

Injury/Issue Overview volgt dezelfde atleetselectie en trainingsevaluatie-zichtbaarheid als Staff Team Overview. Gedeelde coaches zonder toegang tot trainingsevaluaties ontvangen geen individuele indicaties; bij uitgeschakelde training reports worden eveneens geen statussen getoond.

Injury/Issue-coachcommentaar: eigenaar en bevoegde edit-coaches mogen alleen hun eigen commentaar per atleet opslaan/verwijderen. De auteur is altijd de werkelijk ingelogde trainer, ook in view-as-modus. View-only en atleetlogins mogen geen coachcommentaar schrijven. Zowel coachcommentaar als See training volgen de atleetselectie en trainingsevaluatie-zichtbaarheid; verborgen rapporten leveren geen opmerkingen of trainingdetails via dit overzicht.

De Staff Team Overview-tab `Log` is uitsluitend voor trainers/staff. De log toont alleen gebeurtenissen van atleten van de actieve eigen of gedeelde coachweergave. Trainingsevaluaties, weekrapporten en dagelijkse vitals worden aanvullend verborgen wanneer het betreffende rapport voor die trainer niet zichtbaar is of voor de atleet is uitgeschakeld. Een atleetlogin krijgt geen toegang tot de log.


FIT AI-toestemming (4 november 2026): uploadscherm bevat voor atleten een optioneel, standaard uitgeschakeld vakje met Save AI permission, apart van bestand uploaden. Geldt voor bestaande/toekomstige eigen FIT-bestanden inclusief Coros, zonder Garmin OAuth. Coach ziet alleen status/uitleg en kan nooit toestemming namens een atleet opslaan; endpoint controleert eigen atleet en uploadrecht. Migratie 0144 voegt fit_ai_consent_at, fit_ai_withdrawn_at en fit_ai_consent_version toe. Intrekken verwijdert geen bestanden en raakt Garmin-koppeling/toestemming niet. C/D kiest toestemming per activiteitbron: GarminActivity gebruikt FIT-toestemming, ontvangen Garmin-details blijven de bestaande Garmin-toestemming gebruiken. Geen AI zonder geldige toestemming of bij ingetrokken uploadrecht. Privacytekst bijgewerkt. 60 gerichte Garmin-/Watch-tests en manage.py check geslaagd; visuele desktop-/mobiele controle en productie-uitrol nog niet bevestigd.


Hardware acces is uitsluitend beschikbaar voor trainers buiten coach-tools-only. De dashboardsectie wordt server-side alleen voor hen gerenderd. De bestaande toegangscontroles van Polar, Garmin uploads en Garmin-verbindingen blijven van kracht.


Under Dev-module volgt actieve coachinstelling; uitsluitend coachdashboard (geen atleten of coach-tools-only). Eigenaar en bevoegde edit-coach kunnen schakelen via bestaande settingsrechten; view-only niet.
- Een atleet kan een standaard krachtschema uit een gekoppeld trainerplan openen via de Base Planning-versie die op de trainingsdatum geldt. Een persoonlijk slot van een andere atleet verleent geen toegang via het groepsplan.

Reacties op trainingsevaluaties volgen de bestaande evaluatiezichtbaarheid en coach-bewerkrechten. Alleen de eigen atleet kan de popup bevestigen.


Model F is beschikbaar voor alle atleten en hun bevoegde coaches. De F-reader, koppeling en import controleren toegang tot de atleet server-side. Bestaande Garmin/FIT-AI-toestemming blijft vereist voor de modelaanroep; handmatige koppeling verstuurt geen AI-data.

De afzonderlijke instelling Automatically match planned training staat standaard uit. De bevoegde coach en de atleet zelf kunnen die wijzigen. De automatische koppeling gebruikt lokale rondematching.
- Lactate Profile in Staff Team Overview is alleen voor coaches. Het toont de atleten van de actieve eigen of gedeelde coachweergave en verbergt aantallen als trainingsevaluaties niet zichtbaar of voor de atleet uitgeschakeld zijn.


Alleen bevoegde coaches stellen Reorder training segments in Diary in. De instelling breidt de bestaande dagdeel- en datumrechten niet uit. De Diary-opslag gebruikt bij een uitgeschakelde atleetinstelling de bestaande volgorde.


Alleen Loopland-coaches kunnen hun eigen Loopland-huisstijl wijzigen. Andere teams en atleten kunnen deze instelling niet wijzigen.


Undo van plakacties is gebonden aan de uitvoerende coach en plannersoort. Bij herstellen worden actuele coachrechten opnieuw gecontroleerd; view-only toegang of een token van een andere coach is onvoldoende.


De Missing schedule reminder volgt View as, inclusief view-only CoachAccess. De periode volgt de instelling van de weergegeven coach. Alleen zichtbare atleten worden gecontroleerd. Bevestigingen en maandpauzes gelden voor de eigenaar en alle bevoegde meekijkende coaches; dit is een expliciete uitzondering op de blokkade voor view-only wijzigingen. De endpoint controleert actuele toegang. Atleten en de beperkte coach-tools-login krijgen de melding niet.
