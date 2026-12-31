<img src="assets/icon.svg" width="96" align="right" alt="">

# Sloppy Doctor

Sprawdza i naprawia dyskietki PC (1,44 MB, 720 KB, 1,2 MB) w zwykłej **stacji USB**, a potem porównuje stan
przed i po. [English version](README.md)

**Pobieranie:** pliki dla Windows i macOS są w [Releases](../../releases/latest). Programy nie są podpisane, więc
system ostrzeże przy pierwszym uruchomieniu:

- **Windows:** „Więcej informacji”, a potem „Uruchom mimo to”.
- **macOS:** spróbuj otworzyć program, a potem w *Ustawienia systemowe → Prywatność i ochrona* wybierz „Otwórz mimo to”.

Język zmienisz na liście w prawym górnym rogu okna. Bez stacji możesz wybrać „Demo (symulowana dyskietka)”.

**Windows czy macOS?** Jeśli możesz, wybierz Windows. Na macOS program nie sformatuje pojedynczej ścieżki (tylko
całą dyskietkę) i nie odczyta dyskietki, której system nie rozpoznaje. Na Macu nie był jeszcze sprawdzony
z prawdziwą stacją.

## Kolejność pracy

1. **Skanuj** czyta całą dyskietkę i zapisuje jej kopię na komputerze. Niczego na niej nie zmienia.
2. **Ratuj dane** wielokrotnie próbuje odczytać uszkodzone sektory. Też tylko czyta.
3. **Naprawa** zapisuje na dyskietce. Wybierz najłagodniejszy sposób, który pomaga:
   - **Napraw zaznaczone** nadpisuje tylko sektory wybrane na mapie albo na liście „Złe sektory”.
   - **Napraw wszystkie** nadpisuje wszystkie złe i słabe sektory. Gdy to nie pomaga, formatuje ścieżkę
     i odtwarza jej treść.
   - **Tryb siłowy** jest dla sektorów, które przyjmują zapis, ale nie trzymają danych. Formatuje i nadpisuje ich
     ścieżkę różnymi wzorami, po 24 zapisy w serii, aż ożyją. Reszta ścieżki wraca z kopii, ale dawna treść
     nieodczytanych sektorów przepada.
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

## Formatowanie

**Formatuj FAT** zakłada pusty system plików FAT12.

- **Tylko w zaznaczonych sektorach:** pulę wybierzesz z menu „Zaznacz”, np. „Wszystkie dobre sektory”. Reszta jest
  oznaczona w FAT jako zła, więc system nic tam nie zapisze. Sektor 0 jest używany zawsze.
- **Od zera:** każda ścieżka dostaje nowe sektory, program sprawdza je wszystkie i używa tylko tych, które trzymają
  dane. Działa też dla dyskietek pustych, ze zniszczonym początkiem i z innych systemów.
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

Surowy obraz nie ma nagłówka, więc plik musi mieć dokładnie 1 474 560, 737 280 albo 1 228 800 bajtów.

## Co warto wiedzieć

- Stacja USB oddaje tylko gotowe sektory, więc dyskietek Amigi, C64, Maca (400/800 KB) ani zabezpieczonych przed
  kopiowaniem nie da się tu odczytać. Można je sformatować dla PC, ale to kasuje je na zawsze.
- Naprawa przywraca nośnik, a nie treść, której stacja ani razu nie odczytała. Wyjątki to tablica FAT (ma drugą
  kopię) i sektor startowy.
- Sektory z nieodzyskaną treścią pozostają domyślnie nietknięte, bo inny sprzęt może je jeszcze odczytać.
- Jeśli tryb siłowy nie pomaga, w tym miejscu jest zwykle brud albo rysa. Wyczyść głowicę i spróbuj jeszcze raz.
- Kopie i skany są w folderze `SloppyDoctor` w katalogu użytkownika: `.img` to zwykły obraz dyskietki, `.json`
  opisuje jej sektory.
