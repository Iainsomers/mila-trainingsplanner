# UI- en taalafspraken

- Classic en Papendal delen de planneropmaak. Papendal gebruikt de blauwe en groene kleuren en stippen uit Loopland 3.0. Individual Plans en General Plans houden witte tabellen, donkere tekst, bestaande fase- en zonekleuren en gele actuele weken. Op mobiel scrollt de tabel binnen de pagina.

- Cycling FTP (W) is een optioneel veld in Training defaults. In Model F verschijnen HR en Power boven de fietsrit. Ontbrekende metingen verschijnen als een streepje. De rondetabel is horizontaal te schuiven op mobiel.

General bevat een compacte link naar Athlete data voor de eigenaar. De download en de ingeklapte, definitieve verwijderactie hebben aparte formulieren. De verwijderactie verschijnt pas na een export in dezelfde sessie.

- General Plans en Individual Plans tonen pijltjes en een sleepgreep om trainingssegmenten te verplaatsen. De Diary toont dezelfde bediening bij bewerkbare trainingen voor bevoegde coaches en voor atleten waarvoor Reorder training segments in Diary aanstaat.
- Standard input toont boven segment 1 een optioneel Training title-veld. Replace Main zet een ingevulde titel vóór het eerste segment met ` - ` ertussen. Progressieve Z/T-velden gebruiken scherp gescheiden schuine kleurvlakken zoals de Diary.
- Standard input verschijnt voor trainers naast Adjust speed in General Plans en Individual Plans. Het dialoog opent met de herkenbare segmenten uit het actuele Main- of Alternative-veld. Een leeg veld opent met één leeg segment. Vrije notatie blijft beschikbaar als Original text. Het dialoog heeft Add segment, een tekstpreview en Replace Main of Replace Alternative. De Z/T-velden krijgen de plannerkleuren. Extra regels verschijnen bij expliciete Reps = 1. Op smalle schermen worden segmenten blokken met twee kolommen. De gewone Save-knop slaat de training op.
- Alternative heeft in dezelfde planners een eigen Standard input. Elk segment heeft een Activity-keuze (Cycling, XT of Elliptical) en gebruikt duur en Z-zones. Replace Alternative vult het Alternative-veld. Gemengde Alternative-blokken kleuren naar de werkduur per zone, zonder Z1 in de kleurverdeling zodra er hogere zones zijn.

- Stats → Vitals heeft een 1-/3-daagse schakelaar en gekleurde selectievakjes voor de vier reeksen. De browser onthoudt beide voorkeuren per account.
- Op individuele Stats-pagina’s kunnen coaches via de grote atletennaam wisselen. Het menu opent met de ingebouwde browserbediening. De gekozen Workload- of Vitals-periode blijft behouden. In Vitals toont het menu alleen toegankelijke atleten met Daily vitals ingeschakeld.

- De Workload–Vitals-schakelaar toont de actieve pagina met witte tekst op een donkere knop.

- In Stats → Vitals heeft de gezamenlijke grafiek de schalen voor slaapduur en slaapkwaliteit links en voor ochtendhartslag en HRV rechts. De assen tonen de oorspronkelijke waarden op 0, ±0,5, ±1 en ±2 standaardafwijkingen. Slaapduur en slaapkwaliteit worden met één decimaal weergegeven en ochtendhartslag en HRV als hele getallen. De vier doorlopende lijnen hebben verschillende kleuren. De buitenste onderste band is knalrood. De donkergroene en knalrode band zijn elk 5/32 zo hoog als de aangrenzende lichte band. Op mobiel kan de grafiek horizontaal scrollen. De periode wisselt met radioknoppen.

- Athlete Diary toont in de actuele week `Evaluated / total` voor kilometers (totaal en zones), Alternative en Strength wanneer trainingsevaluaties zichtbaar zijn. Het eerste getal telt de geëvalueerde AM/PM-dagdelen. `Not done` blijft uitgesloten. Andere weken tonen één waarde.

- In Athlete Diary verschuiven `Previous week` en `Next week` de startweek telkens exact zeven dagen achteruit of vooruit, ook over jaargrenzen. `Today` zet de startweek terug naar de huidige week. De datumkeuze `Start week` gebruikt hetzelfde compacte datumveld als Individual Plans; er is geen losse jaarkeuze meer.

- Z7 staat voor Strength-minuten en gebruikt middengrijs (`#999999`). In Athlete Diary en Individual Plans krijgen Strength-segmenten in het dagdeel hetzelfde middengrijs als het weeklabel `Strength`. Stats neemt dezelfde interne Z7 mee in ALT-totalen en houdt daar de benaming `ALT Z7`.

- Stats staat als vierde tegel onder Views op de coachhoofdpagina, met dezelfde compacte kaartopmaak als de andere Views. Het verschijnt onafhankelijk van de Under Dev-schakelaar en staat niet meer in Under Dev. Titel en browsertitel zijn Stats, zonder ontwikkellabel. Geen selectieformulier of Selection-knop; direct het bestaande responsieve weekoverzicht. De terugknop gaat naar de coachhoofdpagina en de individuele grafiek terug naar Stats.

- mySASY-coachpagina: onder het meetoverzicht staat `API test data · coach only`. Alleen coaches met bewerktoegang zien `Fetch API test data`; view-only toont de opgeslagen respons. Het JSON-tekstvak is alleen-lezen, escaped en kan binnen het vak scrollen, ook bij lange/onbekende velden. Atleten zien geen diagnostisch vak. De normale verbindings-/bevestigingspagina blijft beschikbaar voor de eigen atleet. Zie INTEGRATIONS.md voor de exacte navigatie.

- COROS-verbindingsstatus toont compacte datums voor laatste controle, geslaagde controle en import, plus een veilige foutstatus. Toon dit op de eigen COROS-pagina en bij de coach in Athlete Settings > Connections; handmatige importacties blijven beschikbaar.

- COROS toont recente activiteiten als compacte kaarten, één kolom mobiel en twee op desktop, met datum/sport en beschikbare duur/afstand/tempo/HR. Per kaart staat `Import FIT for analysis` of een reeds-geïmporteerdmelding. Technische labels en getekende downloadlinks blijven verborgen.

- Standard Strength toont `Delete` alleen voor nooit gebruikte programma’s en leidt daarvoor eerst naar een aparte permanente-verwijderwaarschuwing. Gebruikte programma’s tonen uitsluitend `Archive`. Gearchiveerde programma’s staan in een ingeklapte sectie met View en Restore en verschijnen niet als nieuwe keuze in trainingspopups; een bestaande historische selectie blijft herkenbaar als Archived.

- De individuele Stats-grafiek gebruikt compacte vinkjes onder de grafiek voor Total km, Z1–Z6 en de drie ACWR-reeksen. Actieve zones worden per week in één kolom gestapeld. Total km blijft een afzonderlijke kolom daarnaast; zonder Total gebruikt de zonestapel de volledige kolombreedte. ACWR-reeksen zijn gestreepte lijnen op de rechteras: aerobic Z1–Z3 rood en anaerobic Z4–Z6 groen. De ACWR-as loopt vast van 0,2 tot 2,2 in stappen van 0,2. Gewone horizontale rasterlijnen ontbreken. Bij actieve ACWR staan alleen grenslijnen op 0,8 en 1,3; als geen km-reeks zichtbaar is, worden de drie ACWR-zones lichtblauw, lichtgroen en lichtrood ingevuld. Total km en ACWR total zijn de standaardselectie. De bediening mag op mobiel omlopen en de grafiek behoudt horizontaal scrollen.
- Hover op ieder zichtbaar kilometerstaafdeel toont voor die week het gezamenlijke aantal kilometers van uitsluitend de aangevinkte zones en daaronder de kilometers per aangevinkte zone. De tooltip wordt direct bijgewerkt wanneer een zone wordt aan- of uitgezet. Zonder geselecteerde zones toont een zichtbare Total-kolom alleen Total km.
- De linker km-as gebruikt 4 tot 6 afgeronde labels inclusief nul, met stappen die op 5- of 10-tallen aansluiten. Ieder km-label heeft een lichte horizontale hulplijn. De ACWR-grenslijnen op 0,8 en 1,3 blijven visueel sterker en liggen boven deze hulplijnen.
- De drie grafiekonderwerpen zijn km, ALT min en ACWR. Alleen assen van actieve onderwerpen zijn zichtbaar. Eén actief onderwerp staat altijd links. Bij twee onderwerpen staat het eerste in de volgorde km, ALT, ACWR links en het tweede rechts. Bij alle drie staat km links-buiten, ALT links-binnen en ACWR rechts. De lichte hulplijnen volgen km wanneer km actief is, anders ALT; ACWR behoudt uitsluitend zijn 0,8/1,3-grenslijnen. ALT heeft dezelfde staafbediening als km: een afzonderlijk totaalvinkje en losse Z1–Z6-vinkjes, gekozen zones in één stapel en de totaalkolom daarnaast wanneer beide typen actief zijn.
- Stats toont loopafstanden in hele kilometers in het overzicht, de grafiektooltips en de weeksamenvatting.
- Het Stats-overzicht heeft vier compacte meetkolomselectors boven de tabelwaarden. Selector en sorteeractie staan op één regel; sorteren gebruikt een klein neerwaarts pijltje zonder los tekstlabel en de actieve sortering krijgt de primaire blauwe kleur. De tabel mag op mobiel horizontaal scrollen zodat labels en waarden leesbaar blijven. Reeds gekozen meetwaarden zijn in de andere selectors niet opnieuw beschikbaar; `No column` maakt een positie leeg.
- In Garmin E blijven Chat en Analyze zichtbaar bij bruikbare gemeten laps, ook wanneer de eerste preview nog geen duidelijke Main heeft. Use AM/PM en Add AM/PM zijn in die toestand uitgeschakeld en worden pas actief na een gecontroleerd voorstel.

## Year Planner voor atleten

Bij ingeschakelde Whereabouts-toegang toont de eigen Year Planner de whereabouts-editor. `Camp` staat niet in de keuzelijst voor atleten en bestaande Camp-ranges hebben geen sleep- of resizehandvatten; hun tooltip verwijst naar Camps. Periodisering blijft visueel alleen-lezen. De bestaande Camps-knop boven de planner is de enige ingang voor het wijzigen van kampgegevens.

- Diary en planners gebruiken dezelfde kleurfunctie voor samengestelde herhalingen. Afstandsonderdelen worden naar afstand gewogen, tijdsonderdelen naar seconden, steeds in de opgegeven zonevolgorde. `4×(10' Z2 - 5' Z1)` is 2/3 Z2 en 1/3 Z1; handmatig `4*(5' z2-3' z1)` is 5/8 Z2 en 3/8 Z1, geen Z2→Z3-progressie. Het percentageverloop schaalt mee met de pillbreedte. Na een Diary-celvervanging worden de kleuren opnieuw toegepast.

- Bij Garmin E staat direct boven de preview een status na een wijzigingsverzoek: voorstel bijgewerkt of voorstel ongewijzigd. Een bevestigende chatzin zonder gecontroleerde nieuwe indeling mag niet stilzwijgend suggereren dat Use/Add al die wijziging zal gebruiken.
- Een expliciete Garmin E-zonecorrectie met afstand en bereik moet zichtbaar terugkomen in de Checked E preview voordat `Voorstel bijgewerkt` wordt getoond. Een voorbeeld is `6×250m Z3>Z5`; alleen herhalen in het chatantwoord geldt niet als bijgewerkt voorstel.
- Wanneer een Watch-segment in de kalender gemeten tijd/tempo toont in plaats van de oorspronkelijke segmenttekst, blijft een expliciet progressief zonebereik uit de bron (zoals `1300 m Z2>Z4`) bepalend voor de meerkleurige pill-achtergrond.

- De Garmin-E-chat en `Analyze training` staan ook bij Alternative-kaarten, met dezelfde wrappende actierij en gewone conversatie. Een voorstel activeert Use/Add pas na de Alternative-meetcontrole.

- Garmin E analyseert nieuwe bruikbare opnames automatisch achtereenvolgens. Bij een goed gecontroleerd resultaat klapt de chat in en staan Use/Add direct klaar; Chat blijft beschikbaar voor uitleg/correctie. Een conceptbericht blijft bij updates behouden en voorkomt inklappen. Automatisch gestarte opdrachten verschijnen niet als door de gebruiker getypte berichten. `Analyze training` kan zonder tekstinvoer opnieuw analyseren. Use/Add blijft uitgeschakeld zolang geen gecontroleerde E-preview beschikbaar is. De zonebasis staat bij het voorstel; acties wrappen op smalle schermen. Garmin E Combine ondersteunt twee tot vijf opnames in de volgorde WU, Sprint, maximaal twee Main en CD. Een gecontroleerde Sprint-opname vervangt bij Use/Add het Sprint-segment van het gekozen dagdeel. Voor wijzigingen aan een combinatie met Sprint pas je de bronopname aan en combineer je opnieuw. De server valideert de gekozen rollen en toont eventuele fouten bij de knop. Updates van andere opnames behouden de selectie en de gecombineerde preview.

- De stafschakelaar `Simple` staat compact tussen de Athlete Diary-bediening, op desktop en mobiel. In deze stand zijn sessies niet te openen en tonen ze duidelijk vergrote T-, zone- en A-totalen; de evaluatie blijft op haar gewone plek. Atleten zien de schakelaar nooit.

- Het klokje bij een gemeten training heeft in Athlete Diary en Individual Planner dezelfde betekenis en popup-inhoud. In Individual Planner staat het compact in de sessiekop naast de totalen; aanklikken mag niet tegelijk het trainingsformulier openen.

- De mobiele Athlete Diary opent standaard in Week op de huidige week. Week toont zeven aanklikbare regels met zichtbare AM/PM-sessiekilometers, gekleurde pillen voor loopkilometers vanaf Z2 en Alternative-minuten per zone als `A Z1 30'`, plus evaluatiestatus. Day / Week behoudt de actieve week en dag. Weektotalen en het weekrapport verschijnen uitsluitend in Week.
- De Athlete Info-voorkeur **See whole training in week** staat standaard uit. Als de voorkeur aanstaat, toont de mobiele weekweergave de volledige tekst van de AM- en PM-training in aparte kaders binnen de aanklikbare dagregel. Evalueren gaat via de dagweergave.

Bijgewerkt: 20 oktober 2026.

mySASY gebruikt de officiële ongewijzigde `mySASY account`-knop en het Powered by-logo. Toestemming, accountcontrole en verbonden meetoverzicht hebben compacte Bootstrap-kaarten. Knoppen wrappen op mobiel en de meettabel scrolt binnen de eigen container. Alleen de atleet krijgt verbind-/refresh-/ontkoppelacties; de coachweergave toont opgeslagen metingen.

## Stijl

- De persoonlijke pagina `More > Hardware` groepeert de optionele Oura- en Garmin-koppelingen als afzonderlijke tegels. Een Oura-tegel verschijnt uitsluitend wanneer `Allow Oura connection` voor de ingelogde atleet aanstaat; OAuth-statusmeldingen en acties blijven op deze Hardware-pagina.

- Een samengestelde Main-herhaling met zones per onderdeel, bijvoorbeeld `16*(400m z1-100m z3)`, krijgt één meerkleurige pill. De kleurvlakken volgen de volgorde en afstand van de onderdelen: in dit voorbeeld 80% Z1 en 20% Z3. Gewone progressieve zone- en T-ranges behouden hun stapsgewijze kleurverloop.

- Athlete Settings > General heeft `Automatically import Oura vitals` met uitleg over het lokale controleschema, de bekende apparaattijdzone en de laatste controle. Het vinkje is standaard uit en beschikbaar voor de atleet zelf en bevoegde trainers.

- De klokjespopup heeft achter min/km de kolommen `Avg HR` en `Last 15s HR`, in die volgorde. Ontbrekende gegevens tonen `NA`.

- De AYC-klokjespopup toont achter min/km ook `Last 15s HR`, voor zowel reps als afstandssplits. Ontbrekende metingen worden als `NA` getoond.

- Het AYC-klokje toont bij een duurloop met kilometerlaps de titel `Recorded splits`, met Lap, Distance, Time en min/km. Het laatste korte restant krijgt een eigen regel. Herhaaltrainingen behouden de repweergave.

- Na Use AM/PM staat naast het AYC-klokje een compacte `p/w`-knop. Die opent een kleine popup met `Watch` en `Plan`; de actieve versie is gemarkeerd. Het klokje toont in beide standen de bewaarde Watch-reptijden. De keuzepopup volgt de bestaande trainingsbewerkrechten en staat buiten de team-stackingcontext.

- Flex Planner-rijen groeien mee met de training, met 48 px als minimum. Gebruik rondom de training slechts 2 px verticale padding; reserveer geen lege strook onderaan.
- De Weeks-dropdown in Individual Plans bevat uitsluitend 1, 2, 3, 4, 5, 12, 26 en 100. Ook de lange bereiken zijn echte kalenderweergaven; Previous/Next week behoudt de gekozen lengte. Een wijziging in Weeks wordt automatisch onthouden per ingelogde trainer.
- Compact, functioneel en rustig; planningsinformatie krijgt voorrang op uitlegtekst.
- Gebruik bestaande Bootstrap-componenten en de huidige MiLa-visuele taal.
- Segmenten, zones, totalen en weektypen mogen als compacte pills worden weergegeven.
- Primaire acties zijn duidelijk; secundaire navigatie gebruikt een outline-stijl.
- Voorkom horizontaal scrollen op mobiel behalve waar een bewust desktopoverzicht wordt gebruikt.
- Gebruik het vaste MiLa-logo als browsericoon en als beginschermicoon op iOS en Android.
- Toon in Athlete Input voor trainers de atleetselector direct naast de paginatitel. Behoud bij wisselen het huidige tabblad. Atleten zelf zien op hun persoonlijke instellingen nooit een selector.
- Plaats `New athlete`, de compacte tijdelijke opslagmelding en `Back` rechts in dezelfde kopregel; op mobiel mogen titel, selector en acties overzichtelijk afbreken.
- Toon Z1-Z5 als compacte kaarten met de bestaande zonekleur als bovenrand en een zeer lichte afgeleide achtergrond. De uitleg voor HR-bereiken staat één keer boven de kaarten. Toon de eis dat zones oplopend sneller moeten worden alleen als validatiefout.
- Plaats het compacte LT1-invoerveld direct onder HR bij Z2 en LT2 direct onder HR bij Z3. Gebruik `LT1` en `LT2` als rustige placeholder, zonder de zonekaarten onnodig te verbreden.
- Groepeer Current times als Sprint (T4), Middle Distance (T6/T8/T1/T15), Long Distance (T3/T5/T10) en Road (THM/TM). Lijn `PR` en `Goal` per kaart gelijk uit, geef lege tijdsonderdelen rustige placeholders en houd ingevulde tijden visueel duidelijker.
- Houd Current times compact: op brede schermen staat een smal Sprint-blok naast een breed Middle Distance-blok; daaronder staat Long Distance breed naast Road. Groepsvakken volgen hun inhoudshoogte, binnenkaarten gebruiken alleen een subtiele scheidingslijn en de formaatlegenda staat achter `Time formats`.
- Beperk op het Zones/HR/Speed-tabblad de verticale witruimte rond kop, tabs, zonekaarten, Current times en formulieracties, zodat de volledige invoer op een gangbaar desktopscherm in één viewport past. Toon geen intern Athlete ID in de interface.
- Deel Athlete Input > General op in Basic information, Athlete Diary, Planner permissions, Training defaults en een inklapbare Connections-sectie met teller. `Weeks visible ahead` hoort bij Athlete Diary. Gebruik op desktop twee kolommen en op mobiel één; houd Save/Cancel als compacte sticky actiebalk zichtbaar.
- Noem de twee Year Planner-zichtbaarheidsrechten in Planner permissions `Periodisation and race calendar` en `Whereabouts calendar`; interne veldnamen blijven ongewijzigd. Groepeer `Extended edit rights` en `Can change base planning` visueel onder de subtitel `Editing`.
- Toon Auto WU/CD, WU m en CD m op één regel waar de breedte dat toelaat. Plaats automatische Oura-import direct onder Oura-toegang en maak die coachmatig niet bedienbaar zolang Oura-toegang uitstaat.
- Laat Base planning en Ideal week binnen Athlete Input visueel opgaan in het hoofdscherm: geen tweede Logout, buitenkaart of eigen verticale scrollbar. De ingesloten planner meldt zijn inhoudshoogte aan het bovenliggende scherm. Gebruik een sticky actiebalk, inklapbare blokken met periode en aantal trainingen, een compact Actions-menu en op mobiel één weekdag per rij.
- Nieuwe kopieën van Base planning-blokken krijgen automatisch de eerstvolgende neutrale naam `Block N`, niet een opeenstapeling van `copy`. Toon periodevelden als één bereik met een pijl; houd rustslots visueel ondergeschikt aan trainingen.
- Houd de Athlete Input-tabs sticky bovenaan het venster tijdens verticaal scrollen; de tabs mogen op mobiel over meerdere regels afbreken.
- Gebruik in de Race Calendar-popup dezelfde kolombreedtes voor de kop, atleetrij en afstandsrij. De afstandswaarde en de checkboxen moeten op desktop en mobiel exact onder Distance, Trainer, Athlete en Target uitlijnen.
- In New, Plans, Wishes staat `Edit` alleen bij eigen wishes of voor de productbeheerder; andere gebruikers krijgen alleen de beschikbare like-actie.
- Als `See session km` is ingeschakeld, staat het sessietotaal als zwart `T`-getal compact rechtsboven in iedere sessiecel van de AYC, ook mobiel. Als `See session zones` is ingeschakeld, staan daar kleine kleurpillen met alleen de kilometers afgerond op 0,1 km naast; de kleur bepaalt de zone. Het weektotaal gebruikt dezelfde `T`-notatie, zonder `km`-tekst.
- In de linkerbovenhoek van een AM-cel staan één of meerdere kleine dots voor de whereabouts van die dag, ook wanneer er geen training gepland is. De dotkleur volgt de Year Planner-legenda; overlappende whereabouts tonen meerdere dots.
- De coachbrede variant van `See session km` gebruikt dezelfde compacte `T`-notatie zonder `km`-label in Flex Planner en DCO Training. In Flex reserveert de volledige sessiesamenvatting rechtsboven ruimte voor evaluatie-iconen, zodat de zonekilometers er niet onder vallen.
- In Details Camps kan een trainer met voldoende editrechten de kampnaam direct via de titel bewerken; de titel blijft visueel compact en wordt pas na een klik een invoerveld.
- Staff Team Overview opent zonder atletenlijst. Vitals, Information Quality, Injury/Issue Overview en Quick Coach Report staan als vier responsieve tegels in dezelfde MiLa-stijl als Planning: breed sectiekader, ronde pictogrammen, zware paarse titels en rustige grijze uitleg. Desktop gebruikt drie kolommen, tablet twee en mobiel één. Quick Coach Report toont een compacte tabel per atleet met een periodekeuzemenu, verticale kolomlijnen en gecentreerde kolomkoppen. Evaluaties krijgen een afgekapt tekstfragment met een fitnessbolletje. Een klik opent de training met zonepillen in de Diary-kleuren en daaronder de volledige evaluatietekst. Mobiel staan de fragmenten onder elkaar. Vitalsscores staan rood en gecentreerd. Bij gemiste evaluaties verschijnt onder de evaluatiepreviews de rode melding `Missed evaluations: x`. DCO blijft via zijn eigen Planning-tegel bereikbaar. Log staat afzonderlijk als kleine secundaire tegel onderaan. Een detailweergave gebruikt `Overview` om naar deze tegelpagina terug te keren.
- De Staff Team Overview-tab `Log` toont de onbewerkte gebeurtenissen van exact de laatste 24 uur, nieuwste eerst. Desktop gebruikt een compacte tabel met tijd, atleet, gebeurtenis, details en bron. Op mobiel worden dezelfde kolommen als gelabelde blokken onder elkaar gezet; er wordt inhoudelijk niets weggelaten.

## Terminologie

- Gebruik zichtbaar `Main` en `Strength`, niet `Core` en `Core 2`.
- Intern mogen `CORE` en `CORE2` blijven bestaan.
- Gebruik binnen één scherm consistente knopnamen. In de mobiele AYC heten zowel training als evaluatie `Open`.
- Bestaande productlabels zijn grotendeels Engels; voeg geen willekeurige mix van Nederlands en Engels toe zonder een bredere vertaalbeslissing.
- Coach Settings > Planning toont de compacte dropdown `P(ause)mode` met `Static unless "ap"` en `Active unless "pp"`.

## Kleuren

- Team Pace gebruikt middengroen (`#2E7D5B`) als kleur 1 en warm aubergine (`#8A4F7D`) als kleur 2. Er is nog geen apart teamlogo.
- Z1 t/m Z6 volgen de bestaande zonekleuren.
- Als één herhaalblok in Flex Planner meerdere zones bevat, krijgt de trainingspil een compacte verdeling van de bijbehorende zonekleuren; de trainings- en weektotalen blijven onafhankelijk hiervan berekend.
- Huidige week: geel.
- Huidige dag binnen die week: donkerder geel.
- Weektype is een gekleurde pil: Recovery, Aerobe, Specific, Intense of Taper.
- Race is oranje; belangrijke `Race!` is rood met witte tekst waar die markering wordt gebruikt.
- Year Planner whereabouts gebruiken vaste onderscheidende kleuren: Camp groen, Travel lichtgroen, Test paars, Championship rood, Diamond L roze, Race Gold goud, Race Silver zilver, Race Bronze brons, Race Other oranje, Expermeetings blauw, Medical geel, Brinec lichtoranje en Other donker leigrijs/blauw (`#34495e`).
- Evaluatie voltooid: groen vinkje.
- Weektypekleur moet zichtbaar blijven naast huidige-weekmarkering.

## Mobiele AYC

- De geïnstalleerde mobiele app start via de loginroute. Als een bestaande beginscherm-snelkoppeling rechtstreeks de rootpagina opent, brengt `Start op AYC` een ingelogde atleet alsnog naar de eigen AYC; een Dashboard-link binnen de app blijft werken. Trainers en atleten zonder die voorkeur gaan naar het dashboard.
- In de AM/PM-evaluatiepopup staat `Pain` compact naast RPE. Gebruik de opties 🟢 Fit, 🟠 Some issues, pls explain! en 🔴 Serious issue, talk to staff!; de standaardkeuze is Fit. Verberg de keuzelijst wanneer de coachinstelling uitstaat.
- In de AYC-trainingsevaluatie heten de horlogeknoppen `Polar A`, `Polar B` en `Garmin E`. Een compacte, aanklikbare klokindicator rechtsboven in een AM/PM-cel markeert een overgenomen horlogetraining en opent een mobiel-passende popup met de verwerkte Main-reps: afstand, tijd en min/km. Toon de indicator ook als de sessietotalen uitstaan.
- De Garmin C-lapresultaten tonen ook `Last 15s HR`; op smalle schermen moet de tabel horizontaal te scrollen zijn zodat alle kolommen bereikbaar blijven.
- Een bruikbare Type A-omschrijving toont de acties `Use AM` en `Use PM` rechts naast de omschrijving; op smalle schermen mogen deze knoppen onder de tekst afbreken.
- Toon één week tegelijk.
- Houd weeknavigatie, totaal en weektype bovenaan goed zichtbaar.
- Iedere trainingsdag toont AM en/of PM; lege dagen blijven compact.
- Gebruik expliciete `Open`-knoppen; dubbelklikken mag nooit nodig zijn.
- Bij `Extended edit rights` blijven de AM- en PM-evaluatievelden zichtbaar en openbaar op lege dagdelen; op toekomstige dagen mag de evaluatieknop niet disabled zijn.
- Training- en evaluatiepopups zijn maximaal schermvullend en intern scrollbaar.
- Toon de microfoonknop alleen op mobiel bij het Comment-label. Tijdens opname heeft de knop een duidelijke actieve toestand; één opname mag herkenningstekst nooit verdubbelen.
- De popup voor openstaande evaluaties toont uitsluitend trainingen van de afgelopen zes kalenderdagen, nooit de huidige dag.
- Bestaande waarden moeten direct bij openen zichtbaar zijn.
- Planner, Dashboard en Logout moeten bereikbaar blijven zonder Admin.
- Toon Week reports onderaan de week als een 2×2-grid met dezelfde vier kleuren als desktop.
- Toon bij Daily vitals een compacte hartknop naast de datum; invoer gebeurt in een schermpassende popup. Plaats deze popup buiten de AYC/team-stackingcontext zodat de Bootstrap-backdrop nooit boven het formulier komt. Na opslaan sluit de popup volledig, inclusief backdrop en `modal-open`-status, zonder een paginareload tijdens de mobiele Bootstrap-transitie.
- Toon de vier weekgemiddelden compact in het weeksamenvattingsblok en gebruik `NA` totdat minimaal drie waarden beschikbaar zijn.

## Athlete Input

- Coaches openen Athlete Info direct op een atleetprofiel. Boven de tabs staat één compacte alfabetische atleetselector; op mobiel gebruikt die de beschikbare breedte. New athlete en Back staan in dezelfde ombrekende kop.
- De persoonlijke Athlete settings toont nooit een atleetselector: een atleet kan uitsluitend het eigen profiel openen.

## Desktop AYC

- De knoppen `Previous week`, `Today` en `Next week` verplaatsen op desktop de gewone pagina naar de bedoelde week en behouden de horizontale positie. De kalender heeft geen vaste verticale hoogte of eigen verticale scrollbar: iedere weekrij moet volledig kunnen doorgroeien en de pagina verzorgt het verticale scrollen.

- Behoud de brede tabel en volledige trainingsinformatie.
- Trainerselectie blijft beschikbaar voor trainers.
- Toon alle trainingsonderdelen, zones en tijden.
- Maak toekomstige AYC-trainingen voor atleten visueel niet-bewerkbaar; de coach behoudt de bewerkactie.

## Trainer Planner

- Toon bij een gevulde trainingscel rechtsboven een compacte rode `×` om die specifieke AM- of PM-training direct te verwijderen, gelijk aan de Flex Planner.
- Print de ingestelde 1–12 weken als liggend A4. Verberg navigatie, instellingen, kopieer- en verwijderacties op papier; houd trainingskleuren waar mogelijk aan.
- DCO Training krijgt de Print-knop pas na de atleetselectie en drukt alleen de gekozen atleten, datum en AM/PM-weergave af.

## Year Planner

- Periodisatie bevat ook `Racing` in mediumblauw (`#4a90d9`), donkerder dan Intense. Dit is een bewerkbare trainingsfase; geselecteerde wedstrijden behouden hun eigen racetypekleuren en blokkade.
- Bij het aan-/uitvinken van atleten of coaches blijven de scrollposities van beide selectielijsten en de pagina behouden na de automatische herlaadactie. Een nieuwe groepskeuze begint met de eigen lijstpositie.
- Recovery in de periodisatie gebruikt lichtpaars (`#e4d4f4`) in zowel de kalender als de legenda.
- Toon onder iedere datum in de tabelkop de eerste Engelse weekdagletter: M, T, W, T, F, S, S; hover op de kop toont de volledige Engelse dagnaam en datum.
- Alleen periodisatieblokken hebben links en rechts een compacte sleepgreep om de begin-/einddatum aan te passen. De grepen ondersteunen muis en aanraking, tonen tijdens slepen de nieuwe omvang en stoppen bij wedstrijden. Racecellen krijgen geen sleepgrepen. De bestaande fasekeuze en Whereabouts-bediening blijven beschikbaar.
- De zichtbaarheidsschakelaar naast `Whereabouts` heet `Periodisation/Races`; intern blijft deze laag `training`.
- Wedstrijden staan uitsluitend in de Training-laag van hun atleet, in de Race Type-kleur uit de legenda. De racenaam staat compact vast in de gekleurde cel (met ellipsis bij ruimtegebrek); hover toont de voor die atleet geselecteerde afstand(en). Op wedstrijddagen ontbreken de trainingsfasedropdown en schilder-/plakacties; Whereabouts blijft afzonderlijk bewerkbaar. Meerdere wedstrijden delen de celkleur.
- Plaats de `Race Calendar`-knop naast de legenda; op smalle schermen mag hij naar een volgende regel. Bij de geopende racelijst heet de knop `Back to Yearplanner`. De knop wisselt tussen planner en de geïntegreerde racelijst, zonder de plannerselectie te wissen. Binnen deze racelijst is geen Calendar-keuze beschikbaar.
- Stacked layout is standaard; één, drie of twaalf maanden bepalen de breedte van een stuk.
- Toon na keuze van een Trainer Planning-groep de aparte `Basis - groepsnaam`-planningsrij direct onder `All`; deze keuze is alleen voor trainers zichtbaar. Toon bij de algemene groepskeuze `All` geen gedeelde Basis.
- Houd atleetnamen klein en rijen stabiel van hoogte. Gebruik geen lege placeholder-strepen.
- Whereabouts zijn doorlopende, benoemde ranges. Overlap wordt visueel als diagonale kleurverdeling getoond; de belangrijkste zichtbare naam blijft leesbaar.
- Toon alleen rij-kopieeracties voor de actieve laag: Training of Whereabouts. Plakken werkt alleen binnen het zichtbare periodeblok.
- De atleetweergave is alleen-lezen en toont alleen de legenda van toegestane lagen.

## Stats en DCO

- Stats gebruikt voor atleetselectie dezelfde compacte bediening en dezelfde opgeslagen coachselecties als de Daily Coach Overview.
- Stats scheidt selectie en resultaten in twee stappen. De resultatenkoppen zijn aanklikbaar; afstandskolommen sorteren aflopend en de naamkolom alfabetisch.
- Atleetnamen in Stats zijn aanklikbaar. De detailpagina accepteert een vrij in te vullen heel aantal maanden en toont die periode als een responsieve kilometerstaafgrafiek, met 6 maanden als standaard. Compacte terug- en vooruitpijlen verschuiven steeds één volledige gekozen periode; vooruit is bij de huidige periode uitgeschakeld. Gemiddelde, hoogste en laagste week staan compact onder de grafiek; de pagina vermeldt dat de huidige week nog onvolledig kan zijn.

## Race Calendar

- Add race heeft een Race Type-dropdown met de bestaande zes categorieën; standaard is Race Other geselecteerd. Het type wordt direct bij het aanmaken opgeslagen.
- Add race toont standaard één Date-veld met daaronder de compacte optie `Multiple days`. Inschakelen toont `Until`; dit veld is alleen dan verplicht. Toon bij meerdaagse races start- en einddatum in de lijst/popup, zonder extra velden voor gewone eendaagse races.
- Plaats Group, Athlete en Race Type naast elkaar in het racefilter; op telefoonbreedte staan ze onder elkaar. Race Type heeft All en de bestaande zes categorieën.
- `Delete race` staat linksonder in de wedstrijdpopup; `Close` blijft rechts. Verwijderen is uitgeschakeld zolang Trainer, Athlete of Target bij een atleet is aangevinkt, onafhankelijk van de zichtbare filters. De knop wordt na automatisch opslaan bijgewerkt.
- Het Races-lijstblok is op desktop circa 40% breed, met minimaal 640 px voor leesbare kolommen; op smallere schermen gebruikt het de beschikbare breedte.
- Toon onder Manage distances een compacte Race Type-dropdown. Iedere wedstrijdregel heeft een omlijning van 3 px met links een kleurstrook van 6 px in de Year Planner-legendakleur: Championship rood, Diamond League roze, Gold goud, Zilver zilver, Bronze brons en Other oranje.
- Houd de lijstweergave compact op één regel: datum, een uitgelijnde naamkolom en bestaande afstanden zijn direct zichtbaar.
- Beperk Add race tot een compacte kaartbreedte en open Race Calendar direct vanuit Races zonder tussenpagina.
- Plaats voor trainers naast Add race eerst een groepsfilter (`All` telt als groep) en daarna een daarvan afhankelijke atleetfilter; laat zowel wedstrijdzichtbaarheid als afstandstellers deze combinatie volgen.
- Geef Add race en de Race filter op desktop dezelfde kaartbreedte.
- Laat de hoofdfilter `Show all races` uitschakelen zodra de groep of atleet wordt gewijzigd. Laat de popupfilter alleen `All`, groepen en `Participating athletes` aanbieden; geen individuele atleten. De popup start standaard op `Participating athletes`. Plaats er een compacte Expand all-schakelaar naast, standaard aan.
- Gebruik in de Race Calendar dezelfde oranje/rode akkoordkleuren als bij wedstrijdpillen; plaats het deelnemersaantal als kleine groene badge rechts in de wedstrijdtegel.
- Toon afstandskeuzes en beheeracties pas nadat de gebruiker een wedstrijd opent.
- Splits de atleet-/afstandskolom in aparte kolommen, zodat naam en afstand direct naast elkaar staan. Houd de rijen compact; de selectiekolommen zijn Trainer, Athlete en Target.
- Gebruik voor onbevestigde wedstrijden een witte pil met oranje of rode omlijning; vul de pil pas wanneer trainer en atleet beiden akkoord zijn.
- Start afstandsbeheer ingeklapt en de atleten uitgeklapt. Toon gekozen afstanden als statuspillen achter de atleetnaam en werk die pillen direct bij wanneer een vinkje verandert.

## Formulieren

- De evaluatiepagina met Honoré Hoedts coachkolommen gebruikt op brede schermen maximaal 1800 px: circa 25% voor Questionnaires en 75% voor Filled forms, zodat Plan naast Coach comment past. Op smallere schermen komen deze blokken onder elkaar; tabellen blijven mobiel scrollbaar.
- Bij het ingevulde formulier `Evaluatie seizoen 2025-2026` van Honoré Hoedt staan `Coach comment` en `Plan` als twee compacte tekstkolommen naast iedere antwoordregel, inclusief matrixregels. Sla op bij verlaten van het veld en toon Saving/Saved/foutstatus per formulier. Brede tabellen mogen op mobiel horizontaal scrollen.
- Zet vaste scheidingstekens voor tijdformaten visueel vast waar mogelijk.
- Toon invoerformaten bij complexe PR-velden.
- Behoud ingevoerde waarden na validatiefouten.
- Een popup mag niet groter worden dan het viewport en de opslaanknop moet bereikbaar blijven.
- In Athlete Input heet de zone-tab `Zones. HR, Speed`; binnen die tab staat de sectie `Current times`.
- Focus Points gebruikt een compacte, horizontaal scrollbare matrix op smalle schermen. De focuspuntkolom blijft zichtbaar en Prio is altijd smal. Coachcomments in Comment coaches staan inline en bovenaan uitgelijnd, met initialen uit eerste/laatste username-deel (`Voornaam_Achternaam`) en de volledige tekst in de vaste kleur van die coach. Plan en Progress tonen gewone gedeelde tekst zonder auteur/initialen; een trainer met editrechten overschrijft daar de bestaande tekst. Het kleine plusje staat rechtsboven zonder de commentaarregel omlaag te duwen. De Comment coaches-popup heeft alleen een klein `Overwrite`-vinkje rechtsboven, zonder extra uitlegtekst.
- Focus Points toont Prioriteit compact als —, 🥇, 🥈 of 🥉; klikken opent een klein menu met de vier opties. Er is per atleet maximaal één gouden, zilveren en bronzen medaille; bij een nieuwe keuze schuiven gelijke/lager gerangschikte punten door, waarbij een punt voorbij brons geen medaille meer heeft. De drie Other-namen kunnen met een klein plusje bij de naam per atleet worden aangepast; zonder opgeslagen naam blijven de labels `Other 1`, `Other 2` en `Other 3`.
- In de Year Planner ziet een atleet altijd uitsluitend de eigen atletenrij en eigen whereabouts; geen selectieparameter of coachinstelling mag andere atleten- of coachrijen tonen.
- Met `See desired improvement points` ziet een atleet standaard alleen Focus point en de eigen kolom `Comments athletes`; coachcommentaren blijven verborgen. De coach kan boven de kolom `Plan` per atleet de schuif `Show to athlete` gebruiken; alleen wanneer die aanstaat worden Prio, Plan en Progress aan de atleet getoond. Plan/Progress tonen geen coachinitialen of auteursinformatie. Coaches zien de ingevulde athlete-comments in het volledige overzicht.
- Focus Points biedt trainers met editrechten naast de atleetselector een compacte `.xlsx`-import voor `Comment coaches`; op smalle schermen mag deze onder de selector staan. Gebruik een eigen grid voor deze controls zodat de desktopuitlijning niet afhankelijk is van Bootstrap-formrastergedrag. Toon vóór import een expliciete bevestigingscheckbox en maak duidelijk dat alleen niet-lege cellen de eigen bestaande comments voor atleten in het bestand vervangen; lege cellen en comments van andere trainers blijven behouden. Plan/Progress verandert niet.

## Responsiviteit controleren

Controleer bij relevante UI-wijzigingen minimaal:

- smalle telefoonweergave;
- normale desktopweergave;
- openen, sluiten en opslaan van popups;
- AM en PM afzonderlijk;
- trainer- en atleetrol.

## Trainingspopups en teambekleding

- De dynamische trainingspopups in AYC, Flex Planner en Trainer Planning worden onder `document.body` geplaatst, buiten de stacking context van de teambekleding. De AYC-`today`-popup hoort hier ook direct onder `document.body`: de backdrop wordt daar geplaatst en mag de dialoog niet afdekken. Daardoor blijven popups boven de backdrop klikbaar op desktop en mobiel.
- De Oura-importpopup in AYC wordt ook direct onder `document.body` geplaatst. Na opslaan moet eerst de popup/backdrop volledig worden opgeruimd voordat de AYC wordt vernieuwd; dit voorkomt een onklikbare overlay op mobiel.

## Polar-knoppen

Polar Integration en de Type A/B/C/D-dataweergave gebruiken witte knoptekst op gevulde primaire/secundaire knoppen. Teamkleur 2 overschrijft deze tekstkleur niet.

## Meeting requests

- In Athlete Settings staat `Request meeting`; na aanvraag verandert dit in de datumstatus met een compacte X-annuleerknop.
- DCO Other toont een compacte statusknop bij Info Quality: groen 0–2 dagen, oranje 3–5 dagen en rood vanaf 6 dagen.
- Nieuwe aanvragen tonen de hoofdcoach een Bootstrap-popup met de naam van de atleet; OK markeert de getoonde aanvragen als gezien.

## Polar en DCO Other

- Type C toont ruw/verwerkt min/km, werkelijk venster, status en reden naast elkaar; op smalle schermen staan meetregels als compacte vakken met eigen labels.
- Type D toont tempo-km en HR-km in één compacte tabel, inclusief Unclassified en totaal. HR-invoer heeft vier bovengrenzen en zichtbare Estimated/Remember-keuzes. Bij wisselen van atleet worden diens grenzen opnieuw geladen.
- De optionele AI-toelichting staat los van de vaste tabel. Een niet-beschikbare AI blokkeert het kilometeroverzicht niet. Original Polar JSON staat ingeklapt.
- DCO Other behoudt Vitals als geopende sectie bij vitalkeuze. Show NA is standaard uit en blijft behouden bij wisselen; zonder vinkje worden alleen gemiddelden met minimaal drie bruikbare waarden getoond.
- DCO Other toont naast de vier gemiddelden een `HR zones`-knop met een compacte tabel: atleten verticaal, Z1–Z5 horizontaal. Niet-aansluitende, zelf ingevoerde grenzen krijgen rode tekst; `Show NA` werkt ook voor deze tabel.

In de Year Planner scheidt een 2px grijze lijn de opeenvolgende atleet-/coachrijen. Het raster en de scheiding tussen Periodisation/Races en Whereabouts binnen één atleet blijven dun.

Information Quality toont `Last active in MiLa` als datum en tijd. De compacte pill is groen bij vandaag, oranje bij gisteren en rood bij oudere kalenderdagen, volgens Europe/Amsterdam. Zonder registratie staat NA zonder kleur. De bestaande responsive tabel blijft behouden.

Information Quality reserveert 28% voor de atleetnaam en verdeelt de vier informatiekolommen gelijkmatig (elk 18%). Koppen, pills en NA zijn per informatiekolom gecentreerd. Op mobiel blijft de tabel horizontaal bereikbaar via de bestaande scrollcontainer.

De AYC controleert voor de atleet na een uur zonder interactie opnieuw op openstaande evaluaties, ook bij terugkeer uit de achtergrond. De popup gebruikt verse gegevens zonder paginareload; een geopende evaluatiepopup wordt niet onderbroken.

Race Calendar-lijst gebruikt op brede schermen drie gelijkmatig gevulde kolommen, chronologisch eerst omlaag en dan naar rechts. Extra wedstrijden komen eerst links (22 wordt 8/7/7). Onder 1200px staan de kolommen onder elkaar in dezelfde volgorde. De periodekeuze bevat ook seizoen (1 oktober t/m 30 september).

Race Calendar-popup: Athlete, Attend, Distance, Trainer, Athlete, Target gebruiken gedeelde gridbreedtes op desktop en mobiel. Attend staat eenmaal op de eerste afstandsrij (ook bruikbaar zonder afstanden); Distance-kop en afstandswaarden zijn gecentreerd op dezelfde kolom.

Race Calendar toont tussen wedstrijdnaam en afstanden het aantal Attend-selecties zonder geselecteerde afstand als hetzelfde groene bolletje als de afstandsaantallen. Nul wordt verborgen. De telling volgt de actieve groep-/atleetfilter en wijzigt direct na opslaan van selecties.

Add race: naam en begindatum krijgen elk een halve rij; Add staat op de volgende rij naast Race Type en Multiple days. Hierdoor blijft de volledige begindatum leesbaar. Op mobiel stapelen de velden en knop.

Year Planner toont aaneengesloten dagen van dezelfde wedstrijd als één doorlopende pil met één naam per zichtbare kalenderstrook. Bij een maand-/strookgrens begint een nieuwe pil; de dagelijkse raceblokkade en afstand-hover blijven bestaan.

De wisselknop Race Calendar / Back to Yearplanner staat gecentreerd naast de legenda, heeft in beide standen dezelfde breedte (196px), donker MiLa-blauw (#17324d), gele semibold tekst en een richtingspijl. Op mobiel mag hij onder de legenda afbreken en is hij minimaal 44px hoog.

Year Planner-wisselknop gebruikt gele tekst (#f2c200) op donkerblauw, ook bij hover. Daarnaast staat een gelijkvormige Details Camps-knop voor gebruikers die campdetails mogen zien. De trainerplanning heeft geen losse Races-tegel meer; Details Camps blijft staan. De eigen Races-ingang voor atleten blijft beschikbaar.

De atleetweergave van Race Calendar toont dezelfde groene deelnamebolletjes bij de eigen geselecteerde afstanden en eigen Attend zonder afstand (waarde 1). Ook deze bolletjes verversen na opslaan. Deelname van andere atleten telt daar niet mee en wordt niet getoond.

## Information Quality — ALL-rij

De eerste tabelrij heet ALL en toont de gemiddelde Evaluated- en Vitals-percentages met dezelfde kleurpillen als de atleetrijen. Last active en Meeting request blijven in deze rij leeg.

Garmin C toont bij bruikbare activiteiten een Combine-vinkje en compacte WU/Main/CD-keuze. De bovenste Combine-knop werkt bij twee of drie selecties en toont rolproblemen bij de knop. De gecombineerde preview staat bovenaan; wijzigen van een selectie/rol verwijdert de oude preview. Bediening en beschrijvingsknoppen lopen op smalle schermen door naar de volgende regel; laptabellen blijven horizontaal scrollbaar.

Garmin Combine blijft zichtbaar bij bruikbare lapdata zonder herkende trainingsstructuur. Zo’n activiteit biedt WU en CD, met Main uitgeschakeld; standaard wordt WU gekozen.

Garmin D staat naast Garmin C in de evaluatiepopup en gebruikt dezelfde compacte/mobile bediening. De D-tabel toont Pace Zx naast HR Zx (kolom 7, de effectieve zone) en End HR. Een korte toelichting benoemt de grens 400m of 50s en fallback bij ontbrekende HR/limieten. Opgeslagen D-resultaten tonen Garmin D bij het klokje en ondersteunen dezelfde p/w-wissel en combineren.

Garmin C en D tonen bij gemeten WU/CD alleen het gemiddelde tempo in min/km: totale gemeten duur gedeeld door totale gemeten afstand. Deel-/laptijden en temporanges verschijnen daar niet meer achter. De Main-repweergave en klokdetails blijven behouden.

Bij Garmin C én D tonen Main-blokken op tijd (minuten/seconden) achter de training uitsluitend het gemeten tempo of temporange in min/km. Main-blokken op afstand tonen zowel reptijd(en) als tempo. WU/CD behouden hun ene gemiddelde tempo. De klokdetails veranderen niet.

Daily vitals toont boven de tabel gecentreerde, op mobiel ombrekende metriekvinkjes. Kies maximaal vier. De geselecteerde vinkjes worden automatisch bewaard per ingelogde coach. De keuzes heten Today, 3dAVG, 4wAVG, 6mAVG, SD, Hi-Lo en 1d%. Standaard staan Today, 3dAVG, 4wAVG en Hi-Lo aan. Elk vital krijgt dezelfde subkolommen. De vier vitalblokken zijn even breed, met gecentreerde cijfers en een dikkere verticale lijn bij de start van elk blok. Slaapduur staat zonder eenheid in de cellen. 1d% toont hele procenten. Today kleurt groen boven en rood onder het zesmaandsgemiddelde vanaf één SD, met donkere kleuren bij meer dan twee SD. Bij Morning HR is de richting omgekeerd; bij onbekende of nul spreiding blijft Today neutraal. De tabel scrolt horizontaal op smalle schermen.

Camp details: Comments staat direct na Accommodation, als compact tekstvak van één regel dat verticaal vergroot kan worden. De kolom is sorteerbaar en blijft onderdeel van de horizontaal scrollbare deelnemerstabel op mobiel.

Details Camps toont de vervoerskolommen compact als `✈ → 🚗 → ⛺` en `⛺ → 🚗 → ✈`. De volledige Engelse omschrijving staat in tooltip en toegankelijke naam; de symbolen mogen de betekenis nooit als enige informatiebron dragen.

Bij dubbelzinnige lange Garmin-intervalgroepen staan twee compacte knoppen Distance en Time boven de gegenereerde beschrijving, met de actieve keuze gevuld. Time is actief bij één reeks die strak rond gelijke hele minuten ligt; Distance is actief bij meerdere duidelijke afstandsgroepen. Wisselen past de preview en de Use AM/PM-inhoud aan en verwijdert een eerder gecombineerde preview, zodat geen verouderde keuze wordt opgeslagen. De knoppen lopen op mobiel naar een volgende regel door.

Details Camps heeft vooraan een smalle #-telkolom. De telling volgt uitsluitend de zichtbare rijvolgorde, begint bij 1 en loopt door over atleten en coaches. Na sorteren wordt opnieuw genummerd; dit zijn geen opgeslagen persoonsnummers.


Garmin C/D tonen End HR in de rondetabel en klokpopup; de klok legt uit: laatste 10% van de gemeten repduur, minimaal 15s, Avg HR onder 15s. Avg HR blijft een aparte kolom. Polar behoudt Last 15s HR. De bestaande compacte, scrollbare tabellen blijven behouden.


Stats-weekbalken tonen Z1 onderaan gevolgd door Z2–Z6 in de AYC-zonekleuren. Een dunne rand houdt het lichte Z1 zichtbaar; de compacte legenda kan afbreken en de grafiek blijft op mobiel horizontaal scrollbaar. Hover toont zonekilometers en het weektotaal.


DCO Training gebruikt dezelfde gedeelde pillenkleuring als Flex Planner. Progressieve zones (zoals z2>z3), meerdere zones binnen samengestelde reps en T-bereiken krijgen dezelfde diagonale, gelijk verdeelde kleurvlakken. Gewone éénzonepillen behouden hun bestaande achtergrond. Dit geldt voor AM/PM, mobiel en de printweergave.


Trainingsfoto’s: compacte Add photos-knop naast de Strength-kop, maximaal vijf in totaal, thumbnails van 64px onder het Strength-tekstveld. De browser biedt foto maken/kiezen waar ondersteund. Iedere bestaande thumbnail heeft bij bewerken een Remove-vinkje; wijzigingen worden met Save opgeslagen. Klikken opent de grote foto met browserzoom. Dezelfde thumbnails staan bij Strength (of bij het oorspronkelijke Mob/Tech-segment voor bestaande foto’s) in de trainingsweergaven en DCO; ze stoppen doorklikken op de achterliggende trainingscel. Bestandsfouten verschijnen bij het veld.


Alternative-weektotalen in AYC en de live Flex-telling behouden halve minuten bij progressieve zones, met maximaal één decimaal en zonder overbodige .0. De bestaande meerzonekleuren blijven van toepassing.

Injury/Issue Overview gebruikt een compacte tabel met naam en 5–25 ronde groen/geel/rood-indicatoren (schuifje, standaard 5), oudste links en nieuwste rechts. Grijs betekent ontbrekende data. De legenda en navigatie mogen op mobiel ombreken; de tabel heeft geen desktop-minimumbreedte. Elke indicator heeft een datum-/AM-PM-/statuslabel voor toegankelijkheid en hover.


Injury/Issue-indicatoren zijn toetsenbordbedienbare knoppen wanneer een evaluatie bestaat. Ze openen een alleen-lezen popup met statuskleur/-teken, evaluatietekst en RPE. Meer indicatoren lopen op mobiel naar een volgende regel door; de modal staat buiten de pagina-container en kan verticaal scrollen. De schuif toont het actuele aantal naast het label en in de tabelkop.

Injury/Issue Overview heeft naast de statusreeks een Comments coaches-cel met de auteursteksten in hun vaste trainerkleur en een + rechts. De + opent de eigen commentaartekst; er is geen overschrijven van andere auteurs. Op smalle schermen staan naam, bolletjes en commentaar onder elkaar. See training wisselt van evaluatiepopup naar een afzonderlijke scrollbare trainingspopup met terugknop; beide popups staan buiten de pagina-container.

Strength (CORE2) is een vrij tekstveld zonder zoneplicht en zonder parse-feedback. Het gedeelde formulier toont alle segmenten onder elkaar; de volgorde is per training instelbaar, ook mobiel. De trainingsweergave volgt de opgeslagen segmentvolgorde; zonder aangepaste volgorde geldt WU, Mob/Tech, Strength, Sprint, Main, Alternative, CD. Strength-tekst heeft geen hardloopzonekleur, richttempo of automatisch voorvoegsel in de trainingsweergave. Het formulierveld blijft Strength heten.

Trainingbuilder: één kolom op desktop en mobiel. Naast elke segmentkop staan ↑/↓ en een sleepgreep; de pijltjes aan de boven-/ondergrens zijn uitgeschakeld. Read-only-velden hebben geen verplaatsknoppen. De modal kan verticaal scrollen en de Save-bediening blijft mobiel onderaan beschikbaar. Ook de trainingscellen tonen elk segment op een eigen compacte regel in de gekozen volgorde.


De hoofdknoppen Save/Cancel (en Delete/Reset waar beschikbaar) staan in een vaste footer buiten het scrollbare veldgedeelte, op desktop én mobiel. Save/Load standard staat daaronder helemaal onderaan de modal. Alle knoppen blijven deel van hetzelfde formulier, zodat HTMX en AYC dezelfde opgeslagen velden blijven gebruiken.

Trainer Planner gebruikt voor meerzonekleuren dezelfde gedeelde routine als Flex Planner en DCO. Een bereik toont alle tussenliggende zones met gelijke kleurstroken: Z2>Z4 geeft Z2, Z3 en Z4; een dalend bereik houdt de omgekeerde volgorde. Dit geldt ook na HTMX-verversingen en bij afdrukken. Eén zone houdt zijn gewone kleur.

Garmin D: HR Zx toont de HR-zone van de End HR van de betreffende tabelregel. Geen getoonde HR-zone mag uit Pace Zx of alleen uit een geslaagde trainingsherkenning worden afgeleid; ontbrekende HR/grenzen tonen NA. Dit geldt voor handmatige en automatische laps.


Championships in Trainer Planner (5 november 2026): alle RaceEvent-records met race_type=championship van de planeigenaar verschijnen als extra rode pill in de juiste dagkop van elk trainerplan. Alleen evenementnaam; geen deelnemers, afstanden of deelnamefilter. Meerdaagse evenementen gelden inclusief einddatum en worden op de zichtbare weken begrensd. Meerdere evenementen leveren aparte pills; titels worden geescaped, breken af in smalle kolommen en blijven in Print weeks zichtbaar. Geen trainingsslots, kopieerdata of kilometers toegevoegd. Toegang volgt het bestaande plan-/coachbereik, ook gedeelde view-only coach. Vijf gerichte championship-/kleurtests en manage.py check geslaagd; geen migratie. Visuele desktop-/mobiele controle nog niet uitgevoerd.


Evaluatie per dagdeel (5 november 2026): desktop AM-/PM-previewhelften en mobiele AM-/PM-knoppen openen uitsluitend hun eigen evaluatie. Popup toont datum/dagdeel en actuele weergegeven training (alle tekstsegmenten in weergavevolgorde, veilig als tekst); Watch/Plan-keuze blijft gevolgd. Alleen zichtbare dagdeel wordt gevalideerd/opgeslagen; bestaand status/RPE/pain/commentaar en Watch-resultaat van het andere dagdeel blijven ongemoeid. Herinnering Evaluate opent de bijbehorende slot_index. Compacte flex-popup met scrollbaar middendeel, vaste ombrekende knoppen, 16px mobiele invoervelden, max92dvh en toetsenbordbediening desktop. 9 gerichte tests inclusief werkelijk uitgevoerde JS-open-/savehandlers, behoud PM bij AM-opslag, bestaande evaluatie-/pain-/herinnerings-/mobieltests en manage.py check slagen. Synthetische gerenderde popup visueel gecontroleerd in Chromium op 390x844 en 1440x900; mobiel 390px documentbreedte en dialoog volledig binnen viewport. Geen migratie; productiecontrole nog niet uitgevoerd.


Garmin C/D toont direct na het gemeten verzoek de laps en bestaande trainingskeuzes. Een compacte regel meldt de lopende AI-analyse. Bij reeds begonnen interactie vervangt AI de resultaten pas na Show analysis. Een oudere reactie mag een later geopende C/D-popup niet overschrijven. De melding/knop gebruikt bestaande compacte Bootstrap-stijl, zonder vaste breedte.


6 november — ALT-resultaten hebben Use AM, Use PM, Add AM en Add PM in dezelfde compacte, ombrekende actieregel. Gewone hardloopresultaten behouden uitsluitend Use AM/PM.


Information Quality heeft een compacte Show NA-schuifschakelaar boven de tabel, standaard uit, met GET-parameter show_na=1 voor ingeschakelde weergave. Geen vaste breedte; bestaande tabel blijft op mobiel horizontaal schuifbaar.


Hardware acces is de exacte coachtegelnaam. Het hardwareoverzicht gebruikt dezelfde MiLa-kaarten, één kolom op mobiel, twee vanaf md en drie vanaf lg, met Dashboard-terugknop. Atleetdashboard ongewijzigd.


6 november — Evaluations-tegel verplaatst van Dashboard naar Planning > Views, voor coaches en atleten. De instelling evaluations_enabled van de actieve coach/eigen coach en coach-tools-only-beperking blijven van kracht. Bestaande evaluatiepagina, rechten en inhoud ongewijzigd. Tegel gebruikt responsieve Planning-kolommen. Gerichte evaluatieflow en modulezichtbaarheid voor coach/atleet plus manage.py check gecontroleerd.


Under Dev staat als schuif onder Modules in Coach Settings. Op dashboard vervangt deze optionele tegel Stats en Hardware acces; het submenu gebruikt dezelfde responsieve MiLa-kaarten. Hardware acces verwijst terug naar Under Dev.


Planning > More groepeert Coach tools, Under Dev, Settings en New, Plans, Wishes als bestaande compacte planningkaarten, één kolom op mobiel/twee vanaf md/vier vanaf lg. Alleen New, Plans, Wishes geldt ook voor atleten. Under Dev verwijst terug naar Planning.


Planning bevat View as coach boven de tegelsecties, met bestaande view-only-waarschuwing. De kiezer blijft maximaal360px breed en past op mobiel. Onderliggende templates hebben geen directe Dashboard-/root-terugknoppen meer.


Atleten: Garmin connection behoudt alle bestaande toestemmingsvelden/acties maar staat onder Planning; Garmin uploads staat ernaast/eronder in responsieve kaartgrid. De coachhardwaregroep blijft ongewijzigd.


6 november — hoofdpagina /planning/ heet nu Mila Planner (paginakop en browsertitel). Evaluations heeft een Back-knop naar deze hoofdpagina. Bestaande terugknoppen naar planning_overview met label Planner/Planning/Back to Planning heten consequent Back; links naar specifieke planners en annuleerknoppen blijven ongewijzigd. Gerichte titel-/evaluatienavigatie-/module-/coachselectietests en manage.py check geslaagd.


Atleten: More bevat Hardware naast New, Plans, Wishes in responsieve grid. Hardware opent een eigen overzicht met Back en bestaande Garmin-inhoud. Planning-tegellabels voor coach Athletes en atleet Athlete settings zijn beide Athlete info. Ontbrekende Back-knoppen toegevoegd aan coachtools, wishes en settings.


Gebruik Athlete Diary, General Plans en Individual planner in tegels/paginakoppen/toelichting. De bestaande start-op-AYC-instelling heet Start on Diary en legt uit dat deze naar het dagboek start in plaats van Mila Planner.


Tegeltitels gebruiken voortaan een hoofdletter aan het begin van elk woord, inclusief And/Under/Development. Bijvoorbeeld Athlete Info, Coach Tools, Garmin Uploads (Under Development). Productnamen en acroniemen blijven intact; vrije gebruikersinhoud wordt niet gewijzigd. Officiële labels: Individual Plans, Improvements, Camps.


Mila Planner gebruikt uniforme col-md-6 col-lg-4 tegels: drie naast elkaar op desktop, twee op middelgrote schermen, één op mobiel. Gewone tegels hebben minimumhoogte116px; More-tegels80px met compacte padding/tekst. Mobiel groeit hoogte bij lange inhoud. Standard Trainings is een compacte More-tegel met twee bestaande standaardonderdelen in submenu.


6 november — More toont op desktop vier compacte tegels per rij (col-lg-3); overige categorieën behouden drie (col-lg-4). Middelgrote schermen twee en mobiel één. Gerichte grid-/navigatietest en manage.py check geslaagd.


6 november — More staat op laptop/desktop in één automatische rasterrij, ongeacht vier/vijf zichtbare tegels. Vanaf992px minder padding/witruimte, hoofdtegels80px en More64px; bij schermhoogte<=760px respectievelijk64/56px. Mobiel behoudt bestaande stapeling en automatische inhoudshoogte. Geen overflow verbergen of pagina-afkapping.


6 november — coachtegels volgen expliciet rechts-naar-links per rij. Coach Plannings: Athlete Info, General Plans, Individual Plans, Year Planner, Improvements, Camps, Evaluations. Views: Athlete Diary, Staff Team Overview, Daily Coach Overview Training. More: New/Plans/Wishes, Settings, Coach Tools, Under Dev, Standard Trainings. Flex row-reverse op meerkolomsrijen; More-grid rechts-naar-links met links-naar-rechts tekst. Mobiel volgt de opgegeven lijst van boven naar beneden. Atleten houden eigen categorie-indeling.


6 november — atleten Views volgt rechts-naar-links per rij de volgorde Athlete Diary, Year Planner, Athlete Info, Camps, Improvements, Evaluations. Mobiel dezelfde volgorde van boven naar beneden. Losse Races-tegel verwijderd; races blijven via Year Planner bereikbaar. Bestaande instellingen bepalen welke tegels zichtbaar zijn.


6 november — correctie leesrichting voor BEIDE rollen: alle opgegeven tegelvolgordes gelden van links naar rechts, eerst rij1 dan rij2. Omgekeerde flex-/gridrichting verwijderd; categorieën, lijsten en zichtbaarheid ongewijzigd. More blijft één rij op laptop/desktop. Tien gerichte tests en manage.py check geslaagd.


6 november — hoofdpagina: ondertitels van alle tegels verwijderd voor coach/atleet; alleen titels en bestaande iconen blijven. Desktoptegels verhoogd80→96px, More64→76px; compacte laptopvariant64→76px en More56→64px. Indeling, volgorde, rechten en bestemmingen behouden. Tien gerichte navigatie-/volgordetests en manage.py check geslaagd; geen visuele browsercontrole.


More gebruikt native details/summary (muis, touch en toetsenbord), met pijltje en klein rood telbolletje rechtsboven naast de titel. Standaard ingeklapt. Uitgeklapt blijft laptop/desktop één automatische tegelrij; mobiel bestaande stapeling. Badge met toegankelijk numeriek label en ruimte voor meer cijfers.


6 november — tegelnamen hoofdpagina vergroot naar uniforme1.6rem (ook More en compacte laptopvariant). Alle tegels centreren inhoud verticaal; lange titels mogen omlopen. More/compacte tegels minimaal80px om twee tekstregels te passen. Bestaande iconen/volgorde behouden. Elf gerichte tests en manage.py check geslaagd; geen visuele browsercontrole.


6 november — Evaluations-tegel heeft een ☑-icoon in dezelfde planning-card-icon-cirkel als de andere hoofdtegels, voor coach en atleet. Decoratief icoon is aria-hidden.


6 november — dezelfde rode New-teller staat zowel naast More als rechtsboven op de New, Plans, Wishes-tegel. Bij atleten staat die tegel nu ook als eerste links, vóór Hardware. Teller blijft gebaseerd op New-items afgelopen14 dagen. Elf gerichte tests en manage.py check geslaagd.


6 november — Django Admin-tegel verplaatst van oud dashboard naar More op Mila Planner. Alleen zichtbaar voor het ingelogde coach-adminaccount (bestaande productbeheerdercontrole), onafhankelijk van actieve coachselectie. Bestaande Django-adminrechten behouden. Twaalf gerichte tests en manage.py check geslaagd.


Mobiele Diary-weekkaart heeft ALT-zonepillen naast de hardloopzones, met expliciete eenheid min en bestaande zonekleuren. Alleen niet-nul totalen worden getoond; de regel kan omlopen.


Login: desktop centraal formulier max480px met invoervelden/Login-knop minimaal52px hoog en18px tekst. Mobiel tot768px vrijwel volle breedte,76px hoge velden/knop en24px tekst, ruime labels/tussenruimte. Login heeft viewport=device-width zodat mobiel niet verkleind wordt. Labels gekoppeld aan velden, autocomplete behouden.


Sessiekop Athlete Diary: zwart A-label met daarachter minuten in bestaande session-zone-z1/z2/z3-kleurpillen, zonder extra zoneletters. Tooltip vermeldt Alternative, zone en min. Sessiekop mag omlopen op smalle cellen; loopkm blijven afzonderlijk.


Year Planner: onder All in de atleetselector staat Basis - All wanneer Group=All, of Basis - groepsnaam bij een General Plan. Aan-/uitvinken ververst direct zonder aanvullende atleetselectie. Schema blijft zichtbaar met alleen Basis geselecteerd.


Bij Group=All staan Basis - All en de beschikbare programmagroepen als aparte selectievakjes in Athletes. Basis-selectie wordt direct verstuurd en behouden bij periode-/jaarnavigatie; checkbox All blijft uitsluitend atleten selecteren.


Garmin C/D (6 november 2026): Suggest-invoer en knop staan links van Use AM/PM, binnen dezelfde ombrekende actieregel. Invoer 16px en maximaal160px breed; bediening via klik of Enter. Wacht-/foutmelding bij de activiteit, bestaande preview blijft beschikbaar bij afwijzing. Alleen coaches zien technische AI-status/afwijsredenen; atleten krijgen een korte melding wanneer de suggestie niet bevestigd kan worden.


6 november - Hardware acces: Polar Integration, Garmin uploads en Garmin Connected Athletes hebben bovenaan Back naar het coachhardwareoverzicht. Garmin uploads voor atleten gaat terug naar hun eigen Planning > Hardware. Kopregels kunnen omlopen op mobiel. 23 GarminConnection-tests en manage.py check geslaagd; aanvullende gerichte teruglinkcontrole voor alle drie coachpagina's toegevoegd.


Garmin-preview: wanneer analyse klaar is maar gebruikersinteractie automatisch vervangen verhindert, tonen ook de afzonderlijke activiteitstatussen Analysis ready met Show analysis. Bij een laadfout blijft geen oude pending-melding staan. Invoer en keuzes blijven behouden tot expliciet Show analysis wordt gekozen.


6 november - Year Planner basisvinkjes: change-handlers stonden per ongeluk binnen de change-handler van Group. Nu worden Basis-All en afzonderlijke programmagroepen direct bij paginaladen gekoppeld: aan/uit verstuurt meteen de selectie, zonder eerst Group te wijzigen. Atleetselectie blijft intact; groepswissel voegt geen dubbele handlers toe. JS-regressie voert werkelijke handlers uit voor herhaald aan/uit en groepswissel.


Garmin C/D: oude Suggest-invoer vervangen door Chat-knop met uitklapbaar gesprek per activiteit. Meerregelige invoer16px, gesprek met begrensde scrollhoogte; tekst wordt veilig als tekst getoond. Coach houdt diagnostische afwijsdetails; atleet krijgt alleen kort resultaat. Gevalideerd voorstel wordt expliciet als zodanig benoemd en blijft een preview tot Use AM/PM.


Year Planner: compacte bedieningsbalk en kleinere navigatieknoppen; View, Layout en laagzichtbaarheid passen zonder losse OK-knop direct toe. Selection staat standaard dicht en toont bij één keuze de naam van die atleet, coach of Basis-rij; bij meerdere keuzes toont de samenvatting de aantallen. Geopend gebruikt Selection tabs met tellers voor Athletes, Basis en Coaches en toont het actieve paneel zonder drie permanente kaders naast elkaar. Legend standaard dicht en toont alleen ingeschakelde/toegestane onderdelen. Kwartalen hebben maandkoppen en wekelijkse labels zoals05 Nov, jaarweergave maandlabels, maandweergave dagnummer+weekdag; geen verticaal afgebroken datums. Daglijnen zacht, weekgrenzen duidelijker, maandgrenzen het sterkst. Vaste linkernaamkolom en tweerijige sticky kop; bij smal scherm horizontaal scrollen. Kalenderhoogte gebruikt resterende viewport; mobiel natuurlijke paginahoogte. Viewportmeta toegevoegd voor echt mobiele layout.


6 november — selectie-uitlijning gecorrigeerd: Group boven alle drie kolommen; Basis/Athletes/Coaches hebben gelijke koppen, bovenrand en180px lijsten op desktop. Checkboxen en meerregelige labels gebruiken flex-uitlijning; mobiel natuurlijke hoogte met max180px. Selection-openstand wordt server-side gerenderd via `selection_open`; zonder deze expliciete URL-waarde is het paneel dicht. Dit voorkomt zichtbaar dicht-/openklappen; formulier en periode-links sturen de actuele stand mee.

12 november — de actieve whereabouts-editor verschijnt contextueel na selectie van een cel of range en blijft sticky boven de kalender. De kop benoemt de actieve atleet/coach/Basis-rij; rij en datumbereik worden subtiel gemarkeerd. De compacte acties heten `Apply to all selected` en `Save`. `Save` bewaart de actieve range en sluit daarna de editor.

12 november — een whereabouts-range wordt met gewoon slepen verplaatst. `Ctrl`+slepen kopieert de range. Toon tijdens het slepen vlak bij de aanwijzer `Move` of `+ Copy`, zodat vóór loslaten duidelijk is welke actie volgt. De bestaande begin- en eindgrepen blijven uitsluitend het datumbereik aanpassen.


6 november — Year Planner Race Calendar lichtblauw #EFF6FF met tekst/rand #245A91; Camps lichtgroen #EFF8F1 met tekst/rand #28663D. Donkerdere hover en passende focusrand. Beide knoppen auto-breedte, compact38px hoog met6px afronding, passend bij Back. Tekstkleur blijft leesbaar bij teambranding. Gerichte YearPlanner-tests en manage.py check geslaagd.


Sleep length toont kleur afzonderlijk op low/high in de bestaande range, met contrasterende tekst en datumtooltip. Dit werkt in dezelfde compacte, horizontaal scrollbare vitalstabel op mobiel.


7 november — Extremumkleuren gelden voor alle vier Daily vitals. Sleep length, Sleep quality en HRV: laagste rood, hoogste groen. Morning HR: laagste groen, hoogste rood. Vandaag donker, één/twee dagen terug licht; oudere/volledig gelijke waarden neutraal, meest recente datum bij gedeeld extremum. Daggrens 08:00 en minimum drie waarden blijven gelden. Alleen range-eindpunten gekleurd, met datumtooltip; gemiddelden/NA en rechten ongewijzigd.


8 november — Race Calendar gebruikt binnen de Year Planner één navigatieroute: bij openen verdwijnt de gewone Back-knop en wordt de Race Calendar-knop `← Year Planner`. Periode- en jaarkeuze staan op één compacte regel. Add race is standaard ingeklapt; filters passen direct toe en zijn op mobiel standaard ingeklapt. Wedstrijden staan primair, gegroepeerd per maand, in lichte kaarten met een gekleurde linker statusrand en een afzonderlijke deelnemersteller. De inhoud is gecentreerd tot maximaal 1480px; op mobiel staan filters en wedstrijdkaarten in één kolom.


De popups Zones & times en Today's training staan boven de Bootstrap-achtergrond, ook met teambranding. Desktop en mobiel gebruiken dezelfde Zones & times-popup.

8 november — Athlete Diary desktop heeft bovenaan gelabelde velden voor Start week, Athlete en History, gevolgd door Previous week/Today/Next week en afzonderlijke hulpmiddelen voor Zones & times en Today's training. Week- en totaalkolommen zijn compacter. Week report toont ingeklapt het tekstlabel Week report plus vier kleurindicatoren; klikken opent de vier bestaande tekstvelden en verbreedt de kolom tijdelijk. Er kan maximaal één weekrapport tegelijk openstaan. Desktopdagdelen hebben kleine vaste AM/PM-labels. Gewone celranden en evaluatiekaarten zijn visueel verzacht; invoervelden en betekenisvolle statuskleuren behouden hun afbakening. Mobiele weekrapporten en opslaggedrag blijven ongewijzigd.


8 november — Ingevulde Week report-indicatoren zijn groter, volledig verzadigd en hebben een contrasterende ring; lege indicatoren zijn uniform lichtgrijs. Sessies hebben een rustige scheiding tussen de kleine totaal-/zone-/klokinformatie en de trainingsinhoud, met constante regelafstand. De vier Daily vitals staan desktop in één rustige gedeelde invoergroep met randloze velden en alleen een duidelijke focusmarkering. Feedbackpresentatie is in deze stap bewust niet verder aangepast.

8 november — Desktopfeedback in Athlete Diary toont naast de compacte status maximaal twee regels commentaar in plaats van één sterk afgekorte regel; de volledige tekst blijft via de tooltip beschikbaar. Weekendmarkering is bewust zeer licht, ook in de actuele gele week. De ingeklapte Week report-samenvatting heeft geen losse knopkaart meer maar sluit met een eenvoudige scheidingslijn aan op de Week- en Total-kolommen.

8 november — Desktopfeedback staat in een vaste, over alle dagen uitgelijnde rij direct onder de bijbehorende AM- of PM-sessierij. AM en PM blijven dus gescheiden en visueel gekoppeld aan hun training, zonder verticale verspringing door uiteenlopende trainingsinhoud. Iedere sessie behoudt de eigen aanklikbare status, RPE, pijnindicator en maximaal twee commentaarregels. Mobiele evaluatiekaarten blijven ongewijzigd.


8 november — Sleep quality wordt in Daily vitals altijd met één decimaal getoond, ook bij gehele waarden. Athlete Diary gebruikt lichte gewone cellijnen en een duidelijke donkere bovengrens per week; de dagkop blijft bij scrollen sticky. Zaterdag en zondag hebben een subtiele afwijkende achtergrond. Mobiel blijft de weeksamenvatting staan en wordt via zeven compacte dagknoppen steeds één volledige dagkaart getoond; de huidige dag opent standaard in de actuele week.


8 november — Desktopfeedback per dagdeel staat compact op één regel met status, RPE, pijnindicator en maximaal één tekstregel. Langere tekst is volledig beschikbaar via de tooltip en de bestaande evaluatiepopup. AM en PM blijven afzonderlijk aanklikbaar; opslag, rechten en mobiele evaluatiekaarten zijn ongewijzigd.


8 november — Bij losse Garmin C/D-afstandsblokken in dezelfde training krijgt elk Main-segment de bijbehorende klokregels. Een blok met meerdere reps toont één gemiddelde gemeten reptijd en één tempo op basis van de gezamenlijke afstand. Een losse rep toont zijn eigen tijd en tempo. De Diary gebruikt dezelfde segmenttekst op desktop en mobiel.


Athlete Diary toont bij loopresultaten Add AM en Add PM naast Use AM en Use PM. De actieregel kan op smalle schermen omlopen.


11 november — Een losse numerieke Z1-hartslagbovengrens wordt bij segmenten weergegeven als HR<145 (met de eigen ingestelde waarde). Expliciet ingevulde intervallen en andere zonelabels behouden hun notatie.


Garmin C/D toont een Z2-warming-up als aandachtspunt voor coaches bij de analyse. Atleten krijgen deze diagnostische waarschuwing niet in beeld of in de serverrespons.

Elk ingevuld veld in de weekrapportkolom heeft een groen bolletje. Na opslaan werkt het bolletje direct bij. Bij het openen van de Athlete Diary toont een popup het nieuwste onbevestigde trainercommentaar per week, ook op mobiel.

Garmin E gebruikt de taal van het laatste echte chatbericht. Zonder bericht of bij onduidelijke taal (bijvoorbeeld alleen trainingsnotatie) antwoordt Garmin E in het Engels. Automatische analyse-instructies tellen niet mee voor de taalkeuze.

Toon p en sp boven 90 seconden in minuten en seconden in de trainingsweergave en Garmin E-preview, bijvoorbeeld `p2'15"` voor 135 seconden. De opgeslagen pauselengte blijft leidend voor berekeningen.

De mobiele Day / Week-schakelaar gebruikt een neutrale achtergrond en een lichte actieve knop. Evaluatiesymbolen zijn groen voor vinkjes, rood voor kruisjes, oranje voor pijlen en blauw voor een open rondje. De vorige-weekknop laadt oudere weken zodra de eerste geladen week is bereikt en behoudt de weergavestand.

De mobiele Week-kaart kleurt alleen de kop met het kilometertotaal volgens de trainingsfase. De zonekilometers en vitals staan op een neutrale achtergrond. Een week met meerdere fases heet Mixed.

De horlogeknoppen in de Athlete Diary-evaluatie zijn Polar A, Polar B en Garmin E. Eerder opgeslagen Garmin C/D-resultaten blijven beschikbaar via het klokje.
# Adjust speed

Mob / Tech krijgt in Athlete Diary en Individual Plans geen automatische hartslagindicatie.

De compacte knop **Adjust speed** staat rechts naast het Main-label op dezelfde regel.

De tempopopup toont Z- en T-codes uit Main als pills met de bestaande kalenderkleuren.

In de Main-sectie van Individual Plans en General Plans opent **Adjust speed** een compacte tabel met zones uit de training. Elke correctie kan direct worden ingetypt als `+0:10` of `-0:05`. De pijlen stappen per vijf seconden per kilometer. **Apply** neemt de correctie mee in de trainingseditor. **Save** slaat de training en de correctie op.

Het klokje in Diary en Individual Plans toont gemeten Alternative-rondes per uitklapbaar blok, met bronrondenummer, tijd, zone en hartslag in hele bpm. Bij passende compacte intervallen begint de herhalingsteller bij het eerste werkblok. Een oudere aanloop kan als warming-up worden herkend wanneer dezelfde sport met één rustige Z1-lap begint en direct doorgaat naar een herkenbare intervalreeks.
- In **Manage distances** opent een klik op een afstandspil de categorie **Everyone**, **Men** of **Women**. Everyone is de standaard. Een beperking staat als tekst achter de afstand. Alleen passende afstanden zijn selecteerbaar per atleet.
- **Hide past events** in de wedstrijdkalender is een voorkeur per ingelogde gebruiker en geldt voor iedere periode. Wedstrijden die vóór vandaag zijn afgelopen verdwijnen uit de lijst. In de kalender blijven van lopende meerdaagse wedstrijden alleen vandaag en de komende dagen zichtbaar.
- Individual Plans gebruikt op mobiel de toestelbreedte voor de trainingspopup. De velden staan onder elkaar en invoervelden gebruiken 16 px om automatisch inzoomen op iOS te vermijden. Lange standaardnamen mogen de popup niet verbreden.
- In Coach Settings onder **Planning** staat **Use daycards in individual plans** standaard uit. Day cards heeft ingeklapte filters, zeven dagknoppen, AM/PM-kaarten per atleet en een weekoverzicht met totalen. Desktop gebruikt de weekmatrix.
- Bij mobiele Day cards verbergt de trainingspopup het blok **Save standard** en **Load standard**.


Garmin F: vijf templatevelden vormen zelf de preview. WU blauw, Main 1 rood, Main 2 oranje, Main 3 paars, CD groen. Dezelfde zachte achtergrondkleuren plus segmentnamen worden op de gekoppelde rondes gebruikt. AI schrijft nooit in de templatevelden. Elke tekst- of bronrondewijziging maakt de vorige koppeling ongeldig en schakelt Use AM/PM uit. Late AI-antwoorden mogen nieuwere invoer niet overschrijven. Velden lopen op smalle schermen onder elkaar; de rondetabel scrollt horizontaal binnen de dialoog. Bronrondes blijven vanaf openen zichtbaar.

Garmin F toont lege trainingstekstvelden zonder voorbeeldtekst. De invoerhulp bij bronrondes en herstel blijft beschikbaar.

Bij opnieuw koppelen houdt Garmin F de handmatig ingevulde bron- en herstelrondes vast. Nieuwe AI-suggesties vullen open segmentvelden aan en kunnen herstelrondes toevoegen.

De Garmin F-rondetabel toont Pace Zx, HR last 10% en HR Zx. Zonecellen gebruiken de standaardzonekleuren. Alle tekst- en rondevelden openen zonder voorbeeldtekst.

In de evaluatie staat Model E vóór Model F. De meetpopup van het klokje toont in Diary en Individual Plans de bron van de opgeslagen rondes, ook bij het bekijken van de Plan-versie.

De klokpopup toont Counted zone bij de gemeten herhalingen van Model E en F. Als één herhaling bronrondes uit meerdere zones bevat, toont de rij alle meegetelde zones.

Naast Recovery laps staat Zone determination. De schakelaar begint per geopende Model F-opname op Speed. Wisselen naar HR vereist een nieuwe controle van de koppeling voordat opslaan weer mogelijk is.

Bij openen probeert Model F eerst de geplande hardloop- of Alternative-training van het dagdeel te koppelen. Model F zoekt de Main-blokken in de opname en leidt WU en CD af uit de gemeten rondes aan weerszijden. Een eenduidige match vult de bewerkbare preview in. Anders kan Model E een voorstel doen met de bestaande toestemming. Model F groepeert identieke herhaalde reeksen uit Model E als die samen in drie Main-blokken passen. Anders krijgt het voorstel extra Main-vakken, tot maximaal tien. Handmatige invoer krijgt voorrang op een laat antwoord.
Met Plan en AI kiest de gebruiker welke bron een nieuw voorstel geeft. De gekozen bron wordt bij een geldige preview gemarkeerd.
Bij een handmatig te controleren planpreview mogen gemeten afstanden tot 5% afwijken wanneer de hoofdblokken nog steeds maar op één manier te koppelen zijn. Als Model F terugvalt op Model E, blijft de reden voor de gemiste planmatch zichtbaar.

De vijf Alternative-vakken verschijnen per opname, ook bij tweede en volgende opnames van dezelfde dag.
Na Check assigned laps toont Model F de gekoppelde bronrondes in de invoervakken en het segment per ronde in de tabel. Een ronde die over twee blokken loopt toont beide labels.

Bij hardlopen biedt Add block de keuzes Main en Sprint. Een Sprint staat direct na WU en extra Main-blokken verschijnen vóór CD. Elk blok heeft eigen Source laps. Er is plek voor één Sprint en in totaal tien Main-blokken. Op mobiel lopen de vakken om naar volgende rijen.

Model F toont voor Alternative vijf bewerkbare vakken met bronrondes: WU, Main 1, Main 2, Main 3 en CD. Lange voorstellen met losse werk- en herstelrondes worden in een Main-vak gebundeld. Lege velden worden overgeslagen en de gecontroleerde blokken worden samen in het Alternative-veld opgeslagen. Wijzigingen schakelen Use en Add uit totdat Check assigned laps opnieuw een ondertekende preview geeft.

De Diary kleurt compacte Alternative-blokken met één werkzone en een p-pauze volgens de werkzone. De pauze blijft meetellen in ALT Z1.

Bij hardlopen vraagt Model F om Yes of No bij een zoneafwijking. Met HR vergelijkt het de getelde zone met de gemeten eindhartslagzone, met tempo als terugval bij ontbrekende HR. Met Speed vergelijkt het met de gemeten tempozone. Bij handmatig ingevulde Alternative-blokken tellen de gekozen zones rechtstreeks en worden tijden en rondes lokaal gecontroleerd. Als de gemeten HR-zone afwijkt, toont het klokje de gemeten zone in rood. De getelde zone staat in de tooltip.

In de klokpopup staat bij een afwijkende Main-zone de zone uit het gecontroleerde Model E-voorstel in rood. De getelde zone staat in de tooltip. Voor eerder gemarkeerde rondes zonder opgeslagen voorstelzone gebruikt de popup de beschikbare tempozone als die afwijkt.

Model F nummert de sessies. Selecteer bovenaan twee of meer sessies en kies Combine voor één nieuwe preview. Back to sessions opent de oorspronkelijke opnames opnieuw.

Combine neemt al gecontroleerde loopblokken en bronrondes over als de volgorde, blokrollen en zonebasis bij elkaar passen. Model F hernummert de bronrondes en controleert de combinatie opnieuw vóór Use of Add.
Vanuit de AM-evaluatie toont Model F alleen opnames die vóór 12:00 beginnen. Vanuit PM toont Model F alleen opnames die na 12:00 beginnen. De tijd in de opname bepaalt het dagdeel.

Een rood Diary-klokje opent de popup met ruwe gemeten laps van openstaande opnames, inclusief bronlabel, afstand/tempo indien beschikbaar, tijd, gemiddelde en eindhartslag. Het klokje bij opgeslagen rondes is groen als de opname handmatig is verwerkt en paars bij een automatische koppeling. In Athlete Info kunnen coach en atleet automatische koppeling aanzetten. Die staat standaard uit en vereist Model F. Bij openen van de Diary controleert Model F geplande hardloopsessies met één opname in het dagdeel op een volledige, eenduidige koppeling.
Het rode klokje staat op dezelfde regel als het sessietotaal. Bij een leeg dagdeel blijft het klokje rechts uitgelijnd.
Het rode klokje verschijnt pas nadat de horlogelezer voor dat dagdeel een opname heeft bevestigd die in Model F kan worden geopend. Opgeslagen trainingen zonder meetgegevens hebben geen klokje.

Bij het wijzigen van een hardloopblok in Model F blijven de ingevulde bronrondes staan. Controleer de koppeling opnieuw voordat je opslaat. Dit geldt ook bij gecombineerde opnames.
Als de gebruiker een hardloopblok leegmaakt, gaan de bijbehorende bronrondes naar Excluded laps en controleert Model F de overige koppelingen automatisch. Uitgesloten rondes blijven zichtbaar in de preview en worden niet opgeslagen als belasting of herstel. Check assigned laps gebruikt voor handmatig gecontroleerde koppelingen dezelfde afstandsmarge als de planpreview.

In Model F staan Add AM en Add PM naast Use AM en Use PM. Add gebruikt dezelfde toevoegflow als Model E. Een herkende Pilates- of Strength-opname verschijnt als gecontroleerde krachttraining en kan aan bestaande training worden toegevoegd.

In de mobiele Individual Plans Day cards toont Week per AM- en PM-dagdeel naast het totaal de afstandspills voor de aanwezige zones Z2–Z6. De weektotalen boven de dagen tonen ook Z1.

Model F toont Engelse status- en foutmeldingen onder Recovery laps. Check assigned laps valideert de ingevulde groepen lokaal en geeft bij een geldige koppeling Use en Add vrij.

Model F toont de opnamedatum als DD-MM-JJJJ met uren en minuten uit de opname. De hardlooprondetabel heeft vier kaders voor ronde/afstand/tijd, tempo/tempozone, hartslag/hartslagzone en segment.

De horlogepop-up sluit bij een klik op de achtergrond alleen als de klik daar ook begon. Tekst selecteren vanuit een invoerveld houdt de pop-up open.
- In de trainingsweergave worden duren boven 20 minuten bij Alternative en Strength afgerond op de dichtstbijzijnde hele minuut. De oorspronkelijke tekst en gemeten tijden blijven beschikbaar.
- Coach Settings slaat wijzigingen aan vinkjes en keuzelijsten automatisch per veld op.
- In Athlete Diary staat een kleine witte L op een blauwe achtergrond bij de sessiekop naast het klokje zodra het dagdeel een lactaatmeting bevat. De markering volgt de zichtbaarheid van de trainingsevaluatie en verandert direct na opslaan.
- Lactate Profile toont naast de atletennaam de vijf lactaatzones met de LT1- en LT2-grenzen uit Athlete Info, of 2.0 en 4.0 als standaardwaarden. De rijlabels blijven op vaste grenzen: grijs onder 1, roze van 1 t/m 2, rood boven 2 t/m 4, groen boven 4 tot 8 en blauw vanaf 8 mmol/L. De meetwaarden staan rechts uitgelijnd. Een klik op AM of PM opent de training met de Diary-zonekleuren en geeft waar beschikbaar de opgeslagen Watch-versie voorrang.
- Temporary zone adjustments in Coach Settings toont Adjust zones naast Group in Individual Plans. De trainer selecteert precies één atleet en kan Z1–Z5 in stappen van vijf seconden of handmatig aanpassen. De standaard einddatum is acht weken na aanvang. Opnieuw openen toont de opgeslagen waarden.


Toon bij Garmin-metingen een compacte leesbare bronregel met Garmin en, indien bekend, de toestelnaam. In de Diary staat die alleen in de popup achter het klokje. In Model F staat die direct boven de rondetabel. De bronregel mag afbreken op mobiel.


Model F toont ook bij Alternative het veld Excluded laps. Uitgesloten rondes houden hun oorspronkelijke nummer en krijgen de aanduiding Excluded in de rondetabel.


Ignore distance deviation controleert de handmatig toegewezen Model F-laps, verwijdert overlappende oude herstel-/uitsluitingsnummers en vult de resterende herstelrondes in.


In Model F Recovery laps kan de gebruiker ook een ronde met hoge tempo- of HR-zone expliciet als herstel aanwijzen. Check assigned laps en Match laps with AI respecteren deze keuze en zoeken de overige herstelrondes tussen toegewezen werkblokken.


Model F toont ook bij een gecontroleerde Sprint zonder Main Add AM en Add PM. De bestaande Add-flow bewaart een al aanwezige Main.


Model F toont bij een gecontroleerd Alternative-voorstel ook direct de toegewezen segmenten en Recovery in de laptabel.


Bij heropening met een eerder gecontroleerde Model F-preview verschijnt Previous checked training restored. De Use/Add-knoppen worden direct actief en er wordt geen nieuwe automatische analyse aangevraagd.


Reset choices staat compact naast de groepsnaam in Individual Plans, ook binnen de mobiele filters.


Z0 pills use #fcfcf7 and Z1 pills use #edede3. Athlete Info exposes the additional pace and HR limit and the Z1 range. Show Z0 and Z1 separately is a separate athlete and coach preference; when off, running summaries combine both as Z1.


De Z0/Z1-uitsplitsing bepaalt uitsluitend de totalen en zoneoverzichten. De ingevoerde Z0-trainingstekst en bijbehorende pill-kleur blijven zichtbaar in de Diary, Individual Plans en Base Planning.


De Z0- en Z1-kaarten in Athlete Info houden dezelfde uitlijning van tempo, omrekeneenheid en HR als Z2–Z5. De twee bereiklabels staan samen onder de invoervelden.


De Loopland-huisstijl laadt lokale CSS, lettertypen en afbeeldingen alleen bij ingeschakelde Loopland-accounts. De gedeelde loginpagina behoudt de bestaande opmaak.


Individual Plans gebruikt bij de Loopland-huisstijl een lichte, ondoorzichtige planner met de clubkop. De fasekleuren, zonepills en gele actuele week blijven leesbaar; de weektabellen scrollen horizontaal op mobiel.


Loopland-coachpagina’s gebruiken een licht, ondoorzichtig werkvlak met donkerblauwe clubkop. Het startscherm behoudt de donkere tegels; de atletenweergave behoudt de eigen huisstijl. General Plans behoudt de zone-/fasekleuren en gele actuele week, kan op mobiel horizontaal scrollen en behoudt de compacte afdrukopmaak.


De compacte Undo-knop staat in General Plans rechts boven het trainingsschema en in Individual Plans rechts op de Group/Reset choices-regel boven de atleetselectie, binnen de mobiele filters. De tooltip geeft het doel aan. Bij latere aanpassingen toont Undo een conflictmelding.


De Missing schedule reminder staat als dropdown onder Planning in Coach Settings. De compacte, scrollbare popup toont een lijst met per atleet Noted en 1 month off. Sluiten kan pas wanneer elke keuze succesvol is opgeslagen; de popup kan ook op mobiel na een dagwisseling verschijnen. Een geopende popup verwerkt bevestigingen van andere coaches automatisch.

Model F toont bij het herstellen van een preview de juiste Speed/HR-tekst naast de schakelaar. Een bewuste wissel controleert een reeds toegewezen training opnieuw zonder AI en actualiseert de Main-zones. Een gewone handmatige controle behoudt een bewust ingevoerde zone.
