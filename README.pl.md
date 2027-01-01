<img src="assets/icon.svg" width="96" align="right" alt="">

# Sloppy Doctor

Sprawdza i naprawia dyskietki PC (1,44 MB, 720 KB, 1,2 MB) w zwykłej **stacji dyskietek**, na USB albo wewnętrznej
(`A:`), a potem porównuje stan przed i po. [English version](README.md)

**Pobieranie:** pliki dla Windows i macOS są w [Releases](../../releases/latest), a od wersji 1.0.1 także dla
[Windows 95, 98 i Me](#windows-95-98-i-me). Programy nie są podpisane, więc nowy system ostrzeże przy pierwszym
uruchomieniu:

- **Windows:** „Więcej informacji”, a potem „Uruchom mimo to”.
- **macOS:** spróbuj otworzyć program, a potem w *Ustawienia systemowe → Prywatność i ochrona* wybierz „Otwórz mimo to”.

Język zmienisz na liście w prawym górnym rogu okna. Bez stacji możesz wybrać „Demo (symulowana dyskietka)”.

**Windows czy macOS?** Jeśli możesz, wybierz Windows. Na macOS program nie sformatuje dyskietki fizycznie (zamiast tego
[zapisuje od nowa wszystkie sektory](#formatowanie)) i nie odczyta dyskietki, której system nie rozpoznaje.

**Na Macu** stacja pojawia się na liście dopiero z dyskietką w środku: włóż ją i kliknij ⟳. O hasło administratora
system pyta raz, przy pierwszym otwarciu dyskietki, a zgoda działa do zamknięcia programu.

**Co sprawdzono:** wersję 1.0.0 ze stacją USB Sony w Windows 11, a na Macu z taką stacją samo skanowanie. Naprawę
i formatowanie na Macu sprawdzono dotąd na symulowanej dyskietce i na RAM-dysku. Stacja wewnętrzna w Windows (od
wersji 1.0.1) powinna działać, ale nikt jej jeszcze nie wypróbował. Tryb siłowy bez skanu i nowe rozpoznawanie
podmienionej dyskietki (od wersji 1.0.3) sprawdzono tylko na symulowanych dyskietkach i w emulatorze.

## Windows 95, 98 i Me

`SloppyDoctor-win9x.exe` to osobny, mały program (jeden plik, poniżej 200 KB). Nie wymaga instalacji ani dodatkowych
bibliotek. Ma te same funkcje i daje te same wyniki, bo używa tego samego silnika. Jest przygotowany na
ekrany od 640×480, także z 256 kolorami.

**Nikt go jeszcze nie uruchomił na prawdziwym komputerze z Windows 95 ani 98.** Sprawdzono go w Windows 98 SE
w emulatorze 86Box, na uszkodzonych dyskietkach 1,44 MB w stacji wewnętrznej: skanowanie, naprawę, tryb siłowy
i formatowanie. Stacji USB oraz Windows 95 i Me nikt nie wypróbował. Zacznij od demo, a potem zeskanuj niepotrzebną
dyskietkę. Jeśli coś pójdzie nie tak, zgłoś to razem z treścią zakładki „Dziennik”.

- Przed uruchomieniem skopiuj program na dysk twardy. Skany trafiają do folderu `History` obok niego, po ok. 1,5 MB
  każdy. Jeśli nie da się tam zapisywać, trafią do `C:\SloppyDoctor`.
- Skany możesz przenosić między tą wersją a wersją dla nowych systemów, w obie strony.
- W stacji wewnętrznej program odczyta też dyskietkę, której system nie rozpoznaje, jeśli czytelny jest jej pierwszy
  sektor. Stacja USB może zadziałać, jeśli ma sterownik dla tego systemu, ale wtedy takiej dyskietki nie odczyta.
- Jeśli pierwszy sektor dyskietki jest nieczytelny, Windows 98 nie pozwala czytać także pozostałych, więc cała
  dyskietka wygląda na złą. Jeśli może na niej być coś potrzebnego, nie formatuj jej, tylko najpierw spróbuj ją
  zeskanować w nowszym Windowsie albo na Macu.
- W nowych wersjach Windows ten program obsługuje tylko demo i pliki IMG.

## Kolejność pracy

1. **Skanuj** czyta całą dyskietkę i zapisuje jej kopię na komputerze. Niczego na niej nie zmienia.
2. **Ratuj dane** wielokrotnie próbuje odczytać uszkodzone sektory. Też tylko czyta.
3. **Naprawa** zapisuje na dyskietce. Wybierz najłagodniejszy sposób, który pomaga:
   - **Napraw zaznaczone** nadpisuje tylko sektory wybrane na mapie albo na liście „Złe sektory”, choćby jeden.
     Jeśli wszystkie są dobre, zapisuje ich treść ponownie, żeby ją odświeżyć (nie w wersji dla Windows 95/98).
   - **Napraw wszystkie** nadpisuje wszystkie złe i słabe sektory. Gdy to nie pomaga, formatuje ścieżkę
     i odtwarza jej treść.
   - **Tryb siłowy** jest dla sektorów, które przyjmują zapis, ale nie trzymają danych. Formatuje i nadpisuje ich
     ścieżkę różnymi wzorami, po 24 zapisy w serii, aż ożyją. Reszta ścieżki wraca z kopii, ale dawna treść
     nieodczytanych sektorów przepada. Działa też [bez skanu](#tryb-siłowy-bez-skanu).
4. Po naprawie program sprawdza dyskietkę i otwiera porównanie.

Ważne dane najpierw uratuj (krok 2) i zapisz przez „IMG i pliki → Wyodrębnij pliki”, a dopiero potem naprawiaj.

| Stan | Znaczenie |
|---|---|
| dobry | odczytany bez problemu |
| słaby | odczytany dopiero po kilku próbach, tylko czasami albo podejrzanie wolno |
| uszkodzony | nie udało się go odczytać |
| sprawny, treść utracona | sektor znów działa, ale dawnych danych nie odzyskano (są tam zera) |
| wyłączony z użycia | oznaczony w FAT jako zły, system go omija |

**Zaznaczanie:** klik, Ctrl+klik albo przeciągnięcie na mapie, a Shift+przeciągnięcie obejmuje całe ścieżki.
Przeciągnięcie z Ctrl lub Shift zaczęte na zaznaczonym sektorze odznacza. Kółko myszy powiększa, prawy przycisk
przesuwa. Na Macu zamiast Ctrl używaj Cmd.

## Jak działa tryb siłowy

Zmęczony sektor często przyjmuje zapis bez błędu, a potem czyta się źle. Jeden dodatkowy zapis rzadko pomaga, więc
tryb siłowy wielokrotnie męczy całą ścieżkę. Jedna seria trwa ok. 8 sekund:

| Krok | Co robi program | Po co |
|---|---|---|
| 1 | Formatuje ścieżkę | Tworzy nowe nagłówki sektorów i przerwy |
| 2 | Zapisuje całą ścieżkę 24 razy, za każdym razem innym wzorem niż poprzednio | Wielokrotnie zmienia namagnesowanie |
| 3 | Odsuwa głowicę, wraca i czyta złe sektory oraz całą ścieżkę, po 3 razy | Jeden szczęśliwy odczyt to za mało |
| 4 | Jeśli wszystko się trzyma, oddaje właściwą treść i czyta to samo jeszcze po 5 razy | Trzymać ma się też prawdziwa treść, nie tylko wzór |

Jeśli sektor nie przejdzie kroku 3 albo 4, zaczyna się następna seria. Ich największą liczbę ustawiasz sam.

### Tryb siłowy bez skanu

Jeśli wiesz, które miejsce jest złe, nie musisz skanować całej dyskietki. Wybierz typ dyskietki, zaznacz sektory na
pustej mapie i naciśnij „Tryb siłowy”. Program najpierw odczyta ich ścieżki oraz początek dyskietki i zapisze kopię,
więc treść stracą tylko sektory, których nie da się odczytać.

Bez skanu ścieżki nie są formatowane, chyba że zaznaczysz „Sformatuj też te ścieżki” (niedostępne na macOS).
Niektóre stacje mogą przy formatowaniu skasować też inne ścieżki, a wtedy nie byłoby kopii, z której można je
odtworzyć.

### Wzory

Stacja nie zapisuje bitów wprost, tylko zmiany namagnesowania, a o odstępach między nimi decyduje kodowanie MFM.
Program dobiera bajty, które dają skrajne odstępy:

| Bajty (hex) | Bity | Odstęp między zmianami | Do czego służy |
|---|---|---|---|
| `AA`, `55` | `1010…`, `0101…` | 4 µs | Najrzadsze możliwe zmiany, czyli najmocniejszy sygnał |
| `00`, `FF` | `0000…`, `1111…` | 2 µs | Najgęstsze możliwe zmiany, najtrudniejsze do odczytania |
| `92 49 24` | `100100…` | 3 µs | Odstęp pośredni |
| `6D B6 DB` | `011011…` | na przemian 2 i 4 µs | Ciągłe skoki między gęstym a rzadkim zapisem |
| `F6`, `4E` | `11110110`, `01001110` | mieszany | Bajty, które zwykle zostawia formatowanie |

Czasy dotyczą dyskietek 1,44 MB. Na dyskietkach 720 KB są dwa razy dłuższe.

**Dlaczego nie same jedynki, a potem same zera?** W MFM dają prawie to samo: równie gęste zmiany, tylko przesunięte
o pół bitu. Prawdziwy kontrast jest między `AA`/`55` a `00`/`FF`. Stąd kolejność `AA → 00 → 55 → FF`: rzadkie
i gęste zmiany zawsze idą na przemian.

- **Wszystkie wzory:** osiem wzorów po kolei, trzy razy w serii. Każda seria zaczyna od następnego.
- **Tylko mocny kontrast:** `AA → 00 → 55 → FF` sześć razy w serii.
- **Odświeżanie powierzchni** przy formatowaniu używa tych samych czterech, a na końcu zapisuje `00`, żeby sprawdzenie
  było surowsze.

**Czy to skuteczne?** Na pierwszej dyskietce testowej jeden sektor ożył po ok. 100 zapisach, a inny nie działał jeszcze
po 480. Nie wiadomo, ile daje samo namagnesowanie, a ile to, że głowica ściera brud. Rysa się nie zagoi, więc przy
opornym sektorze najpierw wyczyść głowicę.

## Formatowanie

**Formatuj FAT** zakłada pusty system plików FAT12.

- **Tylko w zaznaczonych sektorach:** pulę wybierzesz z menu „Zaznacz”, np. „Wszystkie dobre sektory”. Reszta jest
  oznaczona w FAT jako zła, więc system nic tam nie zapisze. Sektor 0 jest używany zawsze.
- **Od zera:** każda ścieżka dostaje nowe sektory, program sprawdza je wszystkie i używa tylko tych, które trzymają
  dane. Działa też dla dyskietek pustych, ze zniszczonym początkiem i z innych systemów.
- **Od zera na macOS:** sterowniki Apple dla stacji USB nie potrafią tworzyć ścieżek. Program czyści więc każdy sektor
  zapisem i tak samo sprawdza całą dyskietkę. To naprawia sektory z uszkodzoną treścią, ale nie te z uszkodzonym
  nagłówkiem, a dyskietka musi już mieć właściwy format. Pustą sformatuj najpierw w Windows.
- **Z odświeżaniem powierzchni:** przed sprawdzeniem każda ścieżka jest wielokrotnie zapisywana na przemian wzorami
  `AA`/`00`/`55`/`FF`. To łagodniejszy tryb siłowy dla całej dyskietki.

Późniejsze formatowanie narzędziem systemowym usuwa ten podział.

## Pliki IMG

Menu **IMG i pliki** obsługuje surowe obrazy sektorów (`.img`, `.ima`), takie jakich używają emulatory:

- **Odczytaj dyskietkę do IMG** skanuje dyskietkę i zapisuje wszystkie sektory, bez względu na system plików.
  Nieczytelne sektory wypełnia zerami i podaje ich liczbę.
- **Nagraj IMG na dyskietkę** kopiuje obraz, w razie potrzeby najpierw formatuje, a potem porównuje wynik z plikiem.
- **Otwórz IMG** pokazuje obraz tak jak zeskanowaną dyskietkę, więc możesz obejrzeć i wyodrębnić pliki.
- **Zapisz ten skan jako IMG** zapisuje skan z ekranu, np. po „Ratuj dane”.

Program zachowuje też kopie z niepełnych skanów, np. z trybu siłowego bez skanu. Dopóki taki obraz leży obok swojego
pliku `.json`, „Nagraj IMG na dyskietkę” zapisuje tylko odczytane ścieżki, a reszty dyskietki nie rusza.

Surowy obraz nie ma nagłówka, więc plik musi mieć dokładnie 1 474 560, 737 280 albo 1 228 800 bajtów.

## Co warto wiedzieć

- Stacja PC oddaje tylko gotowe sektory, więc dyskietek Amigi, C64, Maca (400/800 KB) ani zabezpieczonych przed
  kopiowaniem nie da się tu odczytać. Można je sformatować dla PC, ale to kasuje je na zawsze.
- Naprawa przywraca nośnik, a nie treść, której stacja ani razu nie odczytała. Wyjątki to tablica FAT (ma drugą
  kopię) i sektor startowy.
- Sektory z nieodzyskaną treścią pozostają domyślnie nietknięte, bo inny sprzęt może je jeszcze odczytać.
- Przed zapisem program sprawdza, czy w stacji jest ta sama dyskietka, którą skanowano. Porównuje Twoje pliki, a nie
  miejsca, które system zmienia sam (macOS robi to przy każdym podłączeniu dyskietki). Jeśli zmieniły się tylko one,
  program odczytuje je ponownie i przed naprawą uzupełnia kopię. Przy mocno uszkodzonej dyskietce może nie mieć
  pewności. Wtedy niczego nie zapisuje i prosi o ponowny skan.
- Jeśli tryb siłowy nie pomaga, w tym miejscu jest zwykle brud albo rysa. Wyczyść głowicę i spróbuj jeszcze raz.
- Kopie i skany są w folderze `SloppyDoctor` w katalogu użytkownika (w Windows 95/98/Me w folderze `History` obok
  programu): `.img` to zwykły obraz dyskietki, `.json` opisuje jej sektory.
