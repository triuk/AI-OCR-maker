# Plán úprav editoru a ruční kontroly

Podklad z 19. 12. 2026 pro revizi `fa45b82`. Identifikátory F1–F17 odkazují na lokální
posouzení Impeccable v `.impeccable/critique/` pro `src/ocrmaker/ui/index.html`.
Všechny tři etapy byly implementovány 20. 12. 2026. [Kontrola UI](ui-check.md)
obsahuje postup ověření a výsledky měření. Následuje původní rozdělení úloh.

## Rozdělení práce

Koordinátor spravuje společné soubory `app.js`, `app.css`, `viewer.js` a integraci testů.
V první vlně připraví společnou testovací knihovnu podle `tests/test_ui.py`, včetně
generovaných stran a skriptovaných odpovědí. Každý agent pracuje s vlastní dočasnou
knihovnou a vlastním testovacím modulem. Vlnu uzavře koordinátor po společné kontrole.
V jedné vlně má každý soubor právě jednoho vlastníka. Cesty JS a CSS jsou relativní
k `src/ocrmaker/ui/`. Produkční skeny, účty AI ani externí služby nejsou potřeba.

### 1. Ochrana práce před ztrátou

Tři souběžné úlohy. Nejprve zachytit dnešní problém testem, pak ověřit opravu.

| Vlastník | Rozsah | Podmínka dokončení |
|---|---|---|
| A · server | F3 v `workflow.py`, `api.py` a obsluze potvrzení. Do dopadu opakování přidat upravené strany a poznámky, pokud krok ruší Rozvržení. | I při nule textových oprav server odmítne nepotvrzené zahození. Ověřit i poznámku bez změny oblasti, změnu mezi dotazem a potvrzením, zrušení, potvrzení a opakování pozdějšího kroku. Zachovat stávající ochranu ručních oprav. |
| B · Rozvržení | F13, F2 v `previews/regions.js`. Uchovat neuloženou změnu, ukázat chybu u strany a nabídnout opravu, opakování nebo vědomé zahození. Odlišit zrušené potvrzení od chyby serveru. Esc v Pořadí ruší, Enter a Hotovo potvrzují. | Testovat 4 000 a 4 001 znaků, chybu PUT oblasti i poznámky, dvě rychlé změny, návrat po chybě a přepnutí projektu. Po neúspěšném uložení nesmí odejít POST na zpracování ani schválení. Esc bez PUT, Enter s jedním PUT a funkčním Ctrl+Z. |
| C · Ruční kontrola | F1, F10 v `previews/review.js`. Chránit koncept vázaný na stránku a slovo, vyznačit neuloženou změnu, zpřesnit pokyn k uložení. Doplnit ovládání záložek. | Změnit první slovo, otevřít sousední myší i přes sken a vrátit se. Rozepsané znění se nesmí tiše ztratit. Ověřit Ctrl+Enter, Esc, chybu ukládání a přepnutí kroku. Tab vstoupí do záložek jednou, šipky a Home/End vyberou panel. |

Koordinátor předem dohodne s B a C rozhraní pro bezpečný odchod z náhledu.
V `app.js` obslouží přepnutí projektu, kroku a opakování před zrušením editoru.
U opakování počká na dokončení zápisu a načte aktuální dopad podle A, zobrazí
počty a nechá výchozí volbu Zrušit. Ověří aktualizaci seznamu projektů během editace.

### 2. Stovky stran a dlouhé legendy

Začít po stabilizaci ukládání. Přípravu měření lze dělat už během první vlny.

| Vlastník | Rozsah | Podmínka dokončení |
|---|---|---|
| A · měření | F14. Připravit opakovatelnou variantu testu s 2, 240 a 500 stranami. Rozlišit syntetickou odpověď API pro rychlé měření a samostatný průchod skutečnou generovanou knihovnou. | Zapsat počet připojených obrázků, SVG prvků, obrazových požadavků a čas otevření, přiblížení a editace před i po úpravě. Porovnávat stejnou sestavu, zahřátí a velikost okna. |
| B · výkon editoru | F14 v `previews/regions.js`. Využít rozsah viditelných stran z `pageViewport`. Zachovat místo každé strany a stav v datech. Vytvářet obrázky a překryvy jen v okolí výřezu. Přeměřit růst poznámek a přepočet souhrnů před další optimalizací. | Po ustálení odpovídá počet vykreslených skenů a SVG viditelným stranám plus jednomu sousedovi na každé straně. Výjimkou je právě editovaná strana. Cíl pro 240 stran je medián synchronního zoomu pod 50 ms na stejném stroji. Čas není pevný limit CI. |
| C · legendy | F15 v `previews/review.js`. Zapojit společný ovládací prvek od koordinátora, aktualizovat ho při změně překryvu. | V každém režimu jsou dosažitelné první i poslední položka. Ověřit přepnutí režimu z konce řádku, zvětšení okna, dotyk, klávesnici i myš. Bez přetečení zmizí indikátory i nadbytečné zastávky Tab. |

Koordinátor vlastní společnou legendu v `viewer.js` a `app.css`. Při přetečení nabídne
posun se srozumitelným českým názvem na příslušné straně řádku. Zachová přirozený
dotykový posun, kontrast vzorků a výšku skenu. Ověří i běžný náhled mimo Ruční kontrolu.
U Rozvržení projde první a poslední stranu, několik stran při malém zoomu, 1 : 1,
přechod z Importu a zpět, tažení, B, N, pořadí, výběr, zaostřenou poznámku,
Ctrl+Z a opětovné otevření po uložení. Rychlé posouvání nesmí zaměnit sken a překryv.

**Výchozí měření.** Na 1440 × 920 se dvě strany se čtyřmi oblastmi na každé
zopakované v odpovědi GET layout na 240 stran projevily růstem ze 176 na 21 120
potomků `.le-pages`. Z toho 146 → 17 520 prvků uvnitř SVG a 2 → 240 prvků img.
Pět střídavých kliknutí −/+ od 100 % včetně vynucení výpočtu rozměrů dalo
3, 3, 3, 3, 2 ms a 166, 159, 168, 139, 142 ms. Měření nezahrnuje dobu malování,
stahování 240 různých skenů ani OCR. V Ruční kontrole na 390 × 844 měla legenda
866 px v prostoru 356 px, na 320 × 844 zbývalo 286 px.

### 3. Čitelnost a srozumitelnost

- **A** ověří F4 a F7 samostatnými testy a snímky v dočasné knihovně. Použije husté
  sloupce, okraje, otočené oblasti a více než osm článků. Porovná stejný výřez s Importem.
- **B** upraví `previews/regions.js`. Pro F4 zpřístupní čistý pohled bez posunu a změny
  měřítka, omezí kolize štítků s písmem a zachová dostupnost zámku i otočení.
  Pro F6, F9, F12, F16 jasně odliší kontrolu výběru, odeslání a schválení celého
  dokumentu. Po otevření panelu přesune fokus dovnitř a po zavření zpět.
- **C** doplní v `previews/review.js` pro F7 číselné pořadí nezávislé na barvě
  a pro F8 zachová vazbu mezi opravovaným slovem a skenem v nízkém okně.
- **Koordinátor** sjednotí stav kroku v `app.js` (F5), zpřesní chyby rozměrů (F11)
  a v `app.css` seskupí nástroje včetně nápovědy (F17). Pro F8 nejprve zmenší
  zabranou výšku na nízkých displejích. Nový pracovní režim je až možnost po ověření.

## Kontrola po každé vlně

1. Postupovat podle `AGENTS.md`, `CLAUDE.md` a [kontroly UI](ui-check.md).
   Před úpravou GUI načíst Impeccable včetně pravidel pro provedení změn.
2. Spustit cílené testy a sadu prohlížeče podle uvedeného postupu včetně nových modulů.
   Při změně serveru ověřit i úplnou sadu `.venv/bin/python -m pytest -q`.
3. V dočasné knihovně ověřit světlý a tmavý režim, klávesnici, myš a simulovaný dotyk.
   Rozměry 1440 × 920, 1366 × 768, 720 × 460, 390 × 844 a hranice 760/761 px.
   Zkontrolovat změnu velikosti, viditelný fokus, chybové stavy a konzoli.
4. Před případným commitem spustit `scripts/check.sh`, lokální detektor nad zdroji
   i vykresleným postupem a zopakovat Impeccable polish. Zapsat nevyřešené nálezy.
   Skeny a zprávy zůstávají lokální. Zastavit servery a odstranit dočasná data.
