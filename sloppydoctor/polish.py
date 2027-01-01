"""Polish interface texts: {English: Polish}."""

POLISH = {
    "1.44 MB": "1,44 MB",
    "720 KB": "720 KB",
    "1.2 MB": "1,2 MB",
    "sector {0}: {1}": "sektor {0}: {1}",
    "access denied": "odmowa dostępu",
    "the disk is write-protected": "dyskietka jest zabezpieczona przed zapisem",
    "the drive is not ready (no disk?)": "stacja nie jest gotowa (brak dyskietki?)",
    "data error (CRC)": "błąd danych (CRC)",
    "the head cannot find the track": "głowica nie trafia na ścieżkę",
    "sector not found": "nie znaleziono sektora",
    "write error": "błąd zapisu",
    "read error": "błąd odczytu",
    "the device reports a failure": "urządzenie zgłasza awarię",
    "the drive timed out": "przekroczony czas odpowiedzi stacji",
    "the disk was changed": "dyskietka została wymieniona",
    "no disk in the drive": "brak dyskietki w stacji",
    "I/O error": "błąd wejścia/wyjścia",
    "sector header not found": "nie znaleziono nagłówka sektora",
    "wrong track number in the sector header": "niezgodny numer ścieżki w nagłówku",
    "unrecognized or unformatted disk": "nierozpoznany lub niesformatowany nośnik",
    "system error {0}": "błąd systemu nr {0}",
    "The disk is write-protected. Close the write-protect tab in the corner of the disk and try "
    "again.":
        "Dyskietka jest zabezpieczona przed zapisem. Zasłoń okienko blokady w rogu dyskietki i "
        "spróbuj ponownie.",
    "The system denied access to the drive.": "System odmówił dostępu do stacji.",
    "Sloppy Doctor needs an administrator password to read and write floppy disks. It asks once, "
    "and the permission lasts until you close the program.":
        "Sloppy Doctor potrzebuje hasła administratora, by czytać i zapisywać dyskietki. Pyta raz, "
        "a zgoda działa do zamknięcia programu.",
    "Simulation": "Symulacja",
    "weak": "słabe",
    "Not enough memory for the buffer.": "Brak pamięci na bufor.",
    "Drive {0} was not found. Check that it is connected.":
        "Nie ma stacji {0} - sprawdź, czy jest podłączona.",
    "There is no disk in the drive, or the drive is not ready.":
        "Brak dyskietki w stacji albo stacja nie jest gotowa.",
    "Another program is using the disk. Close any file manager windows and files opened from it, "
    "then try again.":
        "Inny program używa dyskietki. Zamknij jej okna w Eksploratorze (Finderze) i otwarte z "
        "niej pliki, a potem spróbuj ponownie.",
    "Size": "Rozmiar",
    "The disk has no readable FAT12 file system.":
        "Na dyskietce nie ma czytelnego systemu plików FAT12.",
    "not used (before the FAT)": "wyłączony z użycia (przed tablicą FAT)",
    "boot sector": "sektor startowy",
    "FAT, copy {0}": "tablica FAT, kopia {0}",
    "root directory": "katalog główny",
    "folder {0}": "katalog {0}",
    "file {0}": "plik {0}",
    "not used (marked in the FAT)": "wyłączony z użycia (oznaczony w FAT)",
    "free space": "wolne miejsce",
    "in use, but no file refers to it": "zajęty, ale bez pliku w katalogu",
    "The selection is too small or too fragmented. The FAT and the root directory need at least "
    "{0} consecutive sectors, with room for files after them.":
        "Pula jest za mała albo zbyt pocięta. Tablica FAT i katalog potrzebują co najmniej {0} "
        "kolejnych sektorów, a dalej musi zostać miejsce na pliki.",
    "Scan": "Skan",
    "Detecting the disk format: {0}?": "Rozpoznaję format dyskietki: {0}?",
    "Reading cylinder {0}, side {1}": "Czytam cylinder {0}, stronę {1}",
    "{0}, sector {1}": "{0}, sektor {1}",
    "The disk in the drive is not the one that was scanned, or its contents have changed since "
    "the scan. Scan it again.":
        "W stacji jest inna dyskietka niż ta zeskanowana albo jej zawartość zmieniła się od czasu "
        "skanu. Zeskanuj ją ponownie.",
    "Cannot confirm that this is the same disk: none of the check sectors is readable.":
        "Nie da się potwierdzić, że to ta sama dyskietka: żaden sektor kontrolny nie jest "
        "czytelny.",
    "Windows cannot read any sector of this disk, so nothing was written. When the first sector is "
    "damaged, Windows 95, 98 and Me refuse to read the rest, even if it is fine. Try to scan the "
    "disk on a newer Windows or on a Mac.":
        "Windows nie może odczytać żadnego sektora tej dyskietki, więc nic nie zapisano. Gdy "
        "uszkodzony jest pierwszy sektor, Windows 95, 98 i Me nie pozwalają czytać reszty, nawet "
        "jeśli jest dobra. Spróbuj zeskanować dyskietkę w nowszym Windowsie albo na Macu.",
    "Pass {0} of {1}, sector {2} (recovered: {3})": "Próba {0} z {1}, sektor {2} (odzyskano {3})",
    "Sector recovered": "Odzyskano sektor",
    "This drive cannot format single tracks, so that step was skipped.":
        "Ta stacja nie obsługuje formatowania pojedynczych ścieżek, więc ten krok pominięto.",
    "{0}\n\nWork was interrupted while restoring track {1}/{2}. Its contents are safe in the scan "
    "saved before the repair: use \"Write IMG to disk\".":
        "{0}\n\nPraca przerwana w trakcie odtwarzania ścieżki {1}/{2}. Jej treść jest bezpieczna "
        "w zapisanym stanie „przed naprawą”: użyj „Nagraj IMG na dyskietkę”.",
    "Formatting one track on this drive also erases others. Only the tracks that had been read were "
    "restored, because the disk was not scanned. Further formatting was turned off.":
        "Stacja przy formatowaniu jednej ścieżki kasuje także inne. Przywrócono tylko wcześniej odczytane "
        "ścieżki, bo dyskietka nie była skanowana. Dalsze formatowanie wyłączono.",
    "Formatting one track on this drive also erases others. The whole disk was rewritten from the "
    "saved copy, and further formatting was turned off.":
        "Stacja przy formatowaniu jednej ścieżki kasuje także inne. Całą dyskietkę zapisano "
        "ponownie z kopii, a dalsze formatowanie wyłączono.",
    "Restoring the whole disk from the saved copy": "Odtwarzam całą dyskietkę z kopii",
    "Track {0}: round {1} of up to {2}, writes: {3}, bad sectors: {4}":
        "Ścieżka {0}: seria {1} z najwyżej {2}, zapisów {3}, złe sektory: {4}",
    "This drive cannot format single tracks, so only writes were used.":
        "Ta stacja nie formatuje pojedynczych ścieżek, więc użyto samych zapisów.",
    "{0}\n\nWork was interrupted while track {1} held test patterns. Its contents are safe in the "
    "scan saved before the repair: use \"Write IMG to disk\".":
        "{0}\n\nPraca przerwana, gdy na ścieżce {1} były wzory testowe. Jej treść jest bezpieczna "
        "w zapisanym stanie „przed naprawą”: użyj „Nagraj IMG na dyskietkę”.",
    "Repairing cylinder {0}, side {1}": "Naprawiam cylinder {0}, stronę {1}",
    "Track {0}/{1} was not formatted: it holds sectors whose contents were not recovered, and "
    "formatting would erase them for good.":
        "Ścieżki {0}/{1} nie sformatowano: są na niej sektory, których treści nie odzyskano, a "
        "formatowanie skasowałoby je na zawsze.",
    "Marking damaged areas as unusable": "Wyłączam uszkodzone miejsca z użycia",
    "Damaged areas were not marked, because the disk has no readable FAT12 file system.":
        "Uszkodzonych miejsc nie oznaczono, bo dyskietka nie ma czytelnego FAT12.",
    "Damaged areas were not marked, because the system area of the disk is itself damaged. Move "
    "the data to another disk.":
        "Uszkodzonych miejsc nie oznaczono, bo uszkodzony jest sam obszar systemowy dyskietki. "
        "Przenieś dane na inną dyskietkę.",
    "Sector {0}: the damaged area holds a folder or data that belongs to no file, so it cannot be "
    "moved safely.":
        "Sektor {0}: uszkodzone miejsce zajmuje katalog albo dane bez pliku, więc nie da się go "
        "bezpiecznie przenieść.",
    "File {0}: the damaged area was not moved, because the sector next to it has unrecovered "
    "contents.":
        "Plik {0}: uszkodzonego miejsca nie przeniesiono, bo obok leży sektor o nieodzyskanej "
        "treści.",
    "There is no free space to move a part of file {0}.":
        "Brak wolnego miejsca, by przenieść fragment pliku {0}.",
    "The FAT could not be written completely. Move the data to another disk.":
        "Zapis tablicy FAT nie powiódł się w pełni. Przenieś dane na inną dyskietkę.",
    "The scan is incomplete. Scan the whole disk before repairing it.":
        "Skan jest niepełny. Przed naprawą zeskanuj całą dyskietkę.",
    "After repair": "Po naprawie",
    "After sector repair": "Po naprawie sektorów",
    "The image size does not match the disk format.":
        "Rozmiar obrazu nie pasuje do formatu dyskietki.",
    "Formatting was stopped. The disk does not hold complete data now.":
        "Przerwano formatowanie. Dyskietka nie zawiera teraz pełnych danych.",
    "Formatting cylinder {0}": "Formatuję cylinder {0}",
    "This disk is not formatted as {0} yet, and macOS cannot create new tracks. Format it once in "
    "Windows. After that it can also be formatted here.":
        "Ta dyskietka nie jest jeszcze sformatowana jako {0}, a macOS nie potrafi utworzyć nowych "
        "ścieżek. Sformatuj ją raz w Windows. Potem da się ją formatować także tutaj.",
    "This drive cannot format tracks. Format the disk with your system's own tool, then write the "
    "image without formatting.":
        "Ta stacja nie obsługuje formatowania. Sformatuj dyskietkę narzędziem systemowym i nagraj "
        "obraz bez formatowania.",
    "Writing was stopped. The disk holds only part of the data.":
        "Przerwano nagrywanie. Dyskietka zawiera tylko część danych.",
    "Writing cylinder {0}": "Zapisuję cylinder {0}",
    "Formatting was stopped. The disk has no file system now, so format it again.":
        "Przerwano formatowanie. Dyskietka nie ma teraz systemu plików, więc sformatuj ją "
        "ponownie.",
    "The disk in the drive is not the one that was scanned: that one had no readable sectors. "
    "Scan it again.":
        "W stacji jest inna dyskietka niż ta zeskanowana: tamta nie miała czytelnych sektorów. "
        "Zeskanuj ją ponownie.",
    "Formatting cylinder {0}, side {1}": "Formatuję cylinder {0}, stronę {1}",
    "This drive cannot format this disk as {0}. Choose another format at the top of the window "
    "and scan the disk again.":
        "Ta stacja nie potrafi sformatować tej dyskietki jako {0}. Wybierz inny format na górze "
        "okna i zeskanuj ją ponownie.",
    "Refreshing cylinder {0}, side {1} with strong contrast":
        "Odświeżam mocnym kontrastem cylinder {0}, stronę {1}",
    "After full format": "Po formatowaniu od zera",
    "Checking was stopped. The disk is physically formatted but has no file system yet.":
        "Przerwano sprawdzanie. Dyskietka jest sformatowana fizycznie, ale nie ma jeszcze systemu "
        "plików.",
    "The scan is incomplete. Scan the whole disk before formatting it.":
        "Skan jest niepełny. Przed formatowaniem zeskanuj całą dyskietkę.",
    "Formatting was stopped. The disk has no complete file system now. Format it again or write "
    "an image from a saved copy.":
        "Przerwano formatowanie. Dyskietka nie ma teraz pełnego systemu plików. Sformatuj ją "
        "ponownie albo nagraj obraz z kopii.",
    "Writing the FAT and the root directory": "Zapisuję tablicę FAT i katalog",
    "Sector 0 does not hold data, and the system starts reading there, so the disk cannot be "
    "formatted. Try force mode on that sector.":
        "Sektor 0 nie trzyma danych, a system zaczyna od niego odczyt. Bez niego dyskietki nie da "
        "się sformatować. Spróbuj na nim trybu siłowego.",
    "Sectors {0} did not accept the FAT, and without them: {1}":
        "Sektory {0} nie przyjęły tablicy FAT, a bez nich: {1}",
    "After FAT format": "Po formatowaniu FAT",
    "repaired": "naprawione",
    "working, contents lost": "sprawne, treść utracona",
    "not used": "wyłączone z użycia",
    "no improvement": "bez poprawy",
    "worse": "pogorszone",
    "contents changed": "zmieniona treść",
    "none": "brak",
    "unreadable sectors: {0}": "nieczytelne: {0} sekt.",
    "sectors not read: {0}": "nieodczytane: {0} sekt.",
    "lost sectors: {0}": "utracone: {0} sekt.",
    "broken FAT chain": "urwany łańcuch FAT",
    "These scans come from disks with different formats.":
        "Te skany pochodzą z dyskietek o różnych formatach.",
    "unchanged": "bez zmian",
    "file|repaired": "naprawiony",
    "new": "nowy",
    "gone": "zniknął",
    "incomplete": "niepełny",
    "Damaged history entry: {0}": "Uszkodzony wpis historii: {0}",
    "INCOMPLETE_FILES.txt": "NIEPELNE_PLIKI.txt",
    "INCOMPLETE_FILES ({0}).txt": "NIEPELNE_PLIKI ({0}).txt",
    "Demo (simulated disk)": "Demo (symulowana dyskietka)",
    "IMG file": "Plik IMG",
    "good": "dobre",
    "bad": "uszkodzone",
    "not read": "nieczytane",
    "Choose two scans to compare.": "Wybierz dwa stany do porównania.",
    "Insert a disk, click ⟳ and choose \"Scan\".":
        "Włóż dyskietkę, kliknij ⟳ i wybierz „Skanuj”.",
    "Insert a disk and choose \"Scan\".": "Włóż dyskietkę i wybierz „Skanuj”.",
    "Side 0: bottom, with the metal hub": "Strona 0: spód, z metalowym krążkiem",
    "Side 1: top, label side": "Strona 1: góra, od etykiety",
    "The sector map will appear here": "Tu pojawi się mapa sektorów",
    "Side {0}": "Strona {0}",
    "Cylinder {0}, side {1}, sector {2}  (no. {3})":
        "Cylinder {0}, strona {1}, sektor {2}  (nr {3})",
    "Status: {0}": "Stan: {0}",
    "Read attempts: {0}": "Próby odczytu: {0}",
    "Last error: {0}": "Ostatni błąd: {0}",
    "Contains: {0}": "Zawiera: {0}",
    "Drive:": "Stacja:",
    "Format:": "Format:",
    "detect": "wykryj sam",
    "Tries per sector:": "Próby na sektor:",
    "Thorough scan (3× slower)": "Skan dokładny (3 × wolniej)",
    "Reset": "Resetuj",
    "1. Scan": "1. Skanuj",
    "2. Rescue data…": "2. Ratuj dane…",
    "3. Repair all…": "3. Napraw wszystkie…",
    "Repair selected…": "Napraw zaznaczone…",
    "Force mode…": "Tryb siłowy…",
    "Format FAT…": "Formatuj FAT…",
    "Stop": "Zatrzymaj",
    "Read disk to IMG…": "Odczytaj dyskietkę do IMG…",
    "Write IMG to disk…": "Nagraj IMG na dyskietkę…",
    "Open IMG…": "Otwórz IMG…",
    "Save this scan as IMG…": "Zapisz ten skan jako IMG…",
    "Extract files…": "Wyodrębnij pliki…",
    "IMG and files": "IMG i pliki",
    "Log": "Dziennik",
    "Disk status": "Stan nośnika",
    "All good sectors": "Wszystkie dobre sektory",
    "Whole disk": "Cała dyskietka",
    "All of side 0": "Cała strona 0",
    "All of side 1": "Cała strona 1",
    "Invert selection": "Odwróć zaznaczenie",
    "Clear selection": "Usuń zaznaczenie",
    "Select": "Zaznacz",
    "No scan": "Brak skanu",
    "Grid": "Siatka",
    "Disk": "Dyskietka",
    "View:": "Widok:",
    "Selecting: click, {0}+click, drag, Shift+drag (whole tracks). With {0} or Shift from a "
    "selected spot: deselects. The mouse wheel zooms the disk, the right button moves it.":
        "Zaznaczanie: klik, {0}+klik, przeciągnięcie, Shift+przeciągnięcie (całe ścieżki). Z {0} "
        "lub Shift od zaznaczonego miejsca: odznacza. Kółko myszy powiększa krążek, prawy "
        "przycisk przesuwa.",
    "Sector": "Sektor",
    "Cylinder / side / no.": "Cylinder / strona / nr",
    "Status": "Stan",
    "Tries": "Próby",
    "Last error": "Ostatni błąd",
    "Contains": "Zawiera",
    "Bad sectors": "Złe sektory",
    "File": "Plik",
    "Files": "Pliki",
    "Before / after": "Porównanie przed / po",
    "Before:": "Przed:",
    "After:": "Po:",
    "legend|After:": "Stan po:",
    "Sector (cyl. / side / no.)": "Sektor (cyl. / str. / nr)",
    "Change": "Zmiana",
    "Before": "Przed",
    "After": "Po",
    "Result": "Ocena",
    "The chosen language could not be saved: {0}": "Nie udało się zapisać wybranego języka: {0}",
    "--- Program state was reset ---": "--- Zresetowano stan programu ---",
    "Repair selected ({0})…": "Napraw zaznaczone ({0})…",
    "Force mode ({0})…": "Tryb siłowy ({0})…",
    "Format FAT ({0})…": "Formatuj FAT ({0})…",
    "Reading…": "Trwa odczyt…",
    "Done.": "Gotowe.",
    "Stopped because of an error.": "Przerwano z powodu błędu.",
    "ERROR: {0}": "BŁĄD: {0}",
    "{0}\n\nRestart the program as administrator?":
        "{0}\n\nUruchomić program ponownie jako administrator?",
    "Unexpected error: {0}\n\nDetails are in the Log tab.":
        "Nieoczekiwany błąd: {0}\n\nSzczegóły są w Dzienniku.",
    "Stopping after the current drive operation…": "Zatrzymuję po bieżącej operacji stacji…",
    "The program is writing to the disk. Stop after the current track and quit?":
        "Trwa zapis na dyskietkę. Zatrzymać go po bieżącej ścieżce i zamknąć program?",
    "The program is reading the disk. Stop and quit?": "Trwa odczyt. Przerwać i zamknąć program?",
    "The drive found no PC sectors on this disk. It is unformatted, demagnetized or from another "
    "system (such as an Amiga, a C64 or an old Mac).\n\nFormat it from scratch as FAT?":
        "Stacja nie znalazła na tej dyskietce żadnych sektorów PC. Jest niesformatowana, "
        "rozmagnesowana albo z innego systemu (np. Amiga, C64, stary Mac).\n\nSformatować ją od "
        "zera jako FAT?",
    "Windows cannot read any sector of this disk.\n\nIt may be unformatted, demagnetized or from "
    "another system (such as an Amiga, a C64 or an old Mac). But it may also be a good disk with "
    "only the first sector damaged, because Windows 95, 98 and Me then refuse to read the rest. If "
    "it may hold anything you need, try to scan it on a newer Windows or on a Mac first.\n\nFormat "
    "it from scratch as FAT? Everything on it will be lost.":
        "Windows nie może odczytać żadnego sektora tej dyskietki.\n\nMoże być niesformatowana, "
        "rozmagnesowana albo z innego systemu (np. Amiga, C64, stary Mac). Może to też być dobra "
        "dyskietka z uszkodzonym tylko pierwszym sektorem, bo Windows 95, 98 i Me nie pozwalają "
        "wtedy czytać reszty. Jeśli może na niej być coś potrzebnego, najpierw spróbuj zeskanować "
        "ją w nowszym Windowsie albo na Macu.\n\nSformatować ją od zera jako FAT? Wszystko, co na "
        "niej jest, przepadnie.",
    "{0}  {1} ({2}, {3}): {4}  Copy: {5}": "{0}  {1} ({2}, {3}): {4}  Kopia: {5}",
    "Scan stopped. Repairing needs a complete scan.":
        "Skan przerwany. Naprawa wymaga pełnego skanu.",
    "Bad sectors ({0})": "Złe sektory ({0})",
    "No readable sectors. The disk can be formatted from scratch.":
        "Brak czytelnych sektorów. Dyskietkę można sformatować od zera.",
    "Incomplete scan.": "Skan niepełny.",
    "Bad sectors: {0}, weak: {1}.": "Uszkodzone sektory: {0}, słabe: {1}.",
    "Everything was read, but weak sectors: {0}. They are worth refreshing.":
        "Wszystko odczytane, ale słabe sektory: {0}. Warto je odświeżyć.",
    "Opened from an IMG file.": "Otwarto z pliku IMG.",
    "The disk reads without errors.": "Nośnik czyta się bez błędów.",
    " No readable FAT12 file system.": " Brak czytelnego systemu plików FAT12.",
    " Files: {0}, incomplete: {1}.": " Pliki: {0}, w tym niepełne: {1}.",
    " Warning: the two FAT copies differ.": " Uwaga: dwie kopie FAT różnią się od siebie.",
    "Rescue data": "Ratuj dane",
    "Unread sectors: {0}. The program will try to read them many more times, moving the head in "
    "from a different side each time. Nothing will be written to the disk.\n\nIt sometimes helps "
    "to clean the drive head, or to take the disk out and put it back in, before another attempt.":
        "Nieodczytane sektory: {0}. Program spróbuje je odczytać jeszcze wiele razy, za każdym "
        "razem dojeżdżając głowicą z innej strony. Na dyskietce nic nie zostanie zapisane.\n\n"
        "Czasem pomaga wyczyszczenie głowicy albo wyjęcie i ponowne włożenie dyskietki przed "
        "kolejną próbą.",
    "Number of passes:": "Liczba podejść:",
    "Rescue": "Ratuj",
    "Cancel": "Anuluj",
    "After rescue": "Po ratowaniu",
    "Updated scan": "Uaktualniony skan",
    "Partial scan": "Częściowy skan",
    "Recovered sectors: {0}.\nStill unreadable: {1}.":
        "Odzyskane sektory: {0}.\nNadal nieczytelne: {1}.",
    "Repair disk": "Napraw dyskietkę",
    "What the program will do with this disk": "Co program zrobi z tą dyskietką",
    "weak sectors: contents are known and will be written again":
        "słabe sektory: treść jest znana, zostanie zapisana na nowo",
    "bad sectors in free space: they held nothing":
        "uszkodzone sektory w wolnym miejscu: nic nie zawierały",
    "FAT sectors restored from the other copy": "sektory FAT odtworzone z drugiej kopii",
    "boot sector replaced with a standard one": "sektor startowy zastąpiony standardowym",
    "sectors with unrecovered contents: left alone by default":
        "sektory z nieodzyskaną treścią: domyślnie nietknięte",
    "FAT sectors unreadable in both copies: left alone":
        "sektory FAT nieczytelne w obu kopiach: nietknięte",
    "sectors already marked as not used: left alone":
        "sektory już wcześniej wyłączone z użycia: nietknięte",
    " and {0} more": " i {0} innych",
    "Unrecovered contents affect: {0}.": "Nieodzyskana treść dotyczy: {0}.",
    "Refresh weak sectors": "Odśwież słabe sektory",
    "If rewriting does not help, format the track and restore its contents from the saved copy":
        "Gdy samo nadpisanie nie pomaga, sformatuj ścieżkę i odtwórz jej treść z kopii",
    "Mark permanently damaged areas as unusable and move their data to good ones":
        "Trwale zepsute miejsca wyłącz z użycia, a dane przenieś w sprawne",
    "Also overwrite sectors with unrecovered contents (other hardware will not be able to recover "
    "them later)":
        "Nadpisz też sektory z nieodzyskaną treścią (nie da się ich potem odzyskać innym sprzętem)",
    "A copy of the current state is saved in {0}. After the repair the program scans the disk "
    "again and shows a comparison.":
        "Kopia obecnego stanu jest zapisana w katalogu {0}. Po naprawie program sam zeskanuje "
        "dyskietkę i pokaże porównanie.",
    "Repair": "Napraw",
    "Repair selected sectors": "Napraw zaznaczone sektory",
    "Selected bad sectors: {0}": "Zaznaczone złe sektory: {0}",
    "Selected good sectors: {0}": "Zaznaczone dobre sektory: {0}",
    "These sectors read without errors. Writing the same contents again refreshes the magnetic "
    "recording.":
        "Te sektory czytają się bez błędów. Ponowne nagranie tej samej treści odświeża zapis "
        "magnetyczny.",
    "contents unknown": "zawartość nieznana",
    ", contents not recovered": ", treść nieodzyskana",
    "{0}  (cylinder {1}, side {2}, sector {3}): {4}{5}":
        "{0}  (cylinder {1}, strona {2}, sektor {3}): {4}{5}",
    "and {0} more": "i {0} kolejnych",
    "The program will write only these sectors and check each of them three times. It will not "
    "format anything.":
        "Program zapisze tylko te sektory i trzy razy sprawdzi każdy z nich. Niczego nie "
        "sformatuje.",
    "FAT sectors unreadable in both copies will be skipped: {0}.":
        "Sektory FAT nieczytelne w obu kopiach zostaną pominięte: {0}.",
    "Also overwrite sectors with unrecovered contents: {0} (their data will be lost)":
        "Nadpisz też sektory z nieodzyskaną treścią: {0} (dane przepadną)",
    "If rewriting does not help, mark these areas as unusable (this also changes the FAT)":
        "Jeśli nadpisanie nie pomoże, wyłącz te miejsca z użycia (zmienia też tablicę FAT)",
    "Force mode": "Tryb siłowy",
    "Selected sectors: {0}, tracks: {1}": "Zaznaczone sektory: {0}, ścieżki: {1}",
    "The disk was not scanned. The program will first read these tracks and save a copy of them, so only "
    "the sectors that cannot be read will lose their contents.":
        "Dyskietka nie była skanowana. Program najpierw odczyta te ścieżki i zapisze ich kopię, więc "
        "treść stracą tylko sektory, których nie da się odczytać.",
    "Each of these tracks will be overwritten with different bit patterns, {0} writes per round, until all "
    "its sectors hold data or the rounds run out. No sector will be marked as unusable.":
        "Każda z tych ścieżek będzie nadpisywana różnymi wzorami bitów, po {0} zapisy w serii, aż "
        "wszystkie jej sektory zaczną trzymać dane albo skończą się serie. Żaden sektor nie zostanie "
        "wyłączony z użycia.",
    "Also format these tracks (helps when the drive cannot find a sector)":
        "Sformatuj też te ścieżki (pomaga, gdy stacja nie znajduje sektora)",
    "Some drives may erase other tracks while formatting, and without a scan there is no copy of them.":
        "Niektóre stacje mogą przy formatowaniu skasować też inne ścieżki, a bez skanu nie ma ich kopii.",
    "The system has changed something on this disk since the scan, so the changed parts were read again.":
        "System zmienił coś na tej dyskietce po skanie, więc zmienione miejsca odczytano ponownie.",
    "Stopped. Nothing was written to the disk.": "Zatrzymano. Na dyskietce nic nie zapisano.",
    "This is a {0} disk, and the map showed a different format. Nothing was written. The map is right now, "
    "so select the sectors again.":
        "To dyskietka {0}, a mapa pokazywała inny format. Nic nie zapisano. Mapa jest już poprawna, więc "
        "zaznacz sektory jeszcze raz.",
    "The disk in the drive is not the one that was scanned.\n\nRun force mode on the selected sectors "
    "anyway? The program will first read their tracks and save a copy of them.":
        "W stacji jest inna dyskietka niż ta ze skanu.\n\nMimo to uruchomić tryb siłowy na zaznaczonych "
        "sektorach? Program najpierw odczyta ich ścieżki i zapisze kopię.",
    "The image {0} holds only {1} sectors, because the rest of that disk was not scanned. Only they will be "
    "written to the disk in drive {2}. Make sure that it is the same disk.":
        "Obraz {0} zawiera tylko {1} sektorów, bo reszty tamtej dyskietki nie skanowano. Tylko one "
        "zostaną zapisane na dyskietce w stacji {2}. Upewnij się, że to ta sama dyskietka.",
    "Selected bad sectors: {0}, tracks: {1}": "Zaznaczone złe sektory: {0}, ścieżki: {1}",
    "All bad sectors: {0}, tracks: {1}": "Wszystkie złe sektory: {0}, ścieżki: {1}",
    "Each of these tracks will be formatted and overwritten with different bit patterns, {0} "
    "writes per round, until all its sectors hold data or the rounds run out. No sector will be "
    "marked as unusable.":
        "Każda z tych ścieżek będzie formatowana i nadpisywana różnymi wzorami bitów, po {0} "
        "zapisy w serii, aż wszystkie jej sektory zaczną trzymać dane albo skończą się serie. "
        "Żaden sektor nie zostanie wyłączony z użycia.",
    "The other sectors of these tracks are restored from the saved copy at the end, even if you "
    "press \"Stop\".":
        "Pozostałe sektory tych ścieżek wrócą na końcu z kopii, także gdy naciśniesz „Zatrzymaj”.",
    "Unread sectors with data: {0}. Their old contents will be lost":
        "Nieodczytane sektory z danymi: {0}. Ich dawna treść przepadnie",
    "Maximum rounds per track:": "Najwyżej serii na ścieżkę:",
    "All patterns (8)": "Wszystkie wzory (8)",
    "Strong contrast only: AA / 00 / 55 / FF": "Tylko mocny kontrast: AA / 00 / 55 / FF",
    "about {0} min at most": "najdłużej ok. {0} min",
    "Bombard": "Bombarduj",
    "Format as FAT": "Formatuj jako FAT",
    "Whole disk: {0}": "Cała dyskietka: {0}",
    "Selected sectors: {0} of {1}": "Zaznaczone sektory: {0} z {1}",
    "The system will store files only in the selected sectors. The rest will be marked as "
    "unusable.":
        "System będzie zapisywał pliki tylko w zaznaczonych sektorach. Reszta zostanie wyłączona "
        "z użycia.",
    "First format the whole disk physically (from scratch, takes a few minutes)":
        "Najpierw sformatuj fizycznie całą dyskietkę (od zera, kilka minut)",
    "First write every sector of the disk anew (takes a few minutes)":
        "Najpierw zapisz od nowa każdy sektor dyskietki (kilka minut)",
    "Refresh the surface with strong contrast, writes per track:":
        "Odśwież powierzchnię mocnym kontrastem, zapisów na ścieżkę:",
    "Skip sectors that are bad or weak now: {0}":
        "Pomiń sektory, które teraz są złe albo słabe: {0}",
    "The disk was not scanned, so there is no copy of it. Everything on it will be lost.":
        "Dyskietka nie była skanowana, więc nie ma jej kopii. Cała jej zawartość przepadnie.",
    "There will be no copy, because the drive cannot read anything from this disk. If it holds "
    "data from another computer, that data will be lost for good.":
        "Kopii nie będzie, bo stacja nic z tej dyskietki nie czyta. Jeśli są na niej dane z "
        "innego komputera, przepadną na zawsze.",
    "All files on the disk will be erased ({0}). ": "Znikną wszystkie pliki z dyskietki ({0}). ",
    "The current contents of the disk will be erased. ":
        "Dotychczasowa zawartość dyskietki zniknie. ",
    "A copy of everything that could be read stays in {0}.":
        "Kopia tego, co dało się odczytać, zostaje w {0}.",
    "Format": "Formatuj",
    "Every track gets new sectors, and the program checks all of them. The file system will use "
    "only those that hold data well":
        "Każda ścieżka dostanie nowe sektory, a program sprawdzi je wszystkie. System plików "
        "powstanie tylko z tych, które dobrze trzymają dane",
    "macOS cannot format disks physically, so the program erases every sector by writing it and "
    "then checks all of them. The file system will use only those that hold data well":
        "macOS nie potrafi formatować dyskietek fizycznie, więc program wyczyści każdy sektor "
        "zapisem, a potem sprawdzi je wszystkie. System plików powstanie tylko z tych, które "
        "dobrze trzymają dane",
    " and belong to the selection.": " i należą do zaznaczonej puli.",
    " Before the check, each track is written {0} times with alternating AA / 00 / 55 / FF "
    "patterns, which adds about {1} min.":
        " Przed sprawdzeniem każda ścieżka zostanie {0} razy zapisana na przemian wzorami AA / 00 "
        "/ 55 / FF, co wydłuży pracę o ok. {1} min.",
    "Space for files: {0:.0f} KB. The FAT and the root directory will take sectors {1}–{2}.":
        "Miejsce na pliki: {0:.0f} KB. Tablica FAT i katalog zajmą sektory {1}–{2}.",
    " Selected sectors before them ({0}) will not be used.":
        " Zaznaczone sektory przed nimi ({0}) nie będą używane.",
    " Only one copy of the FAT fits in this selection instead of two.":
        " W tej puli mieści się tylko jedna kopia tablicy FAT zamiast dwóch.",
    " The root directory will hold at most {0} entries, so use subfolders if you have many files.":
        " Katalog główny pomieści najwyżej {0} wpisów, więc przy wielu plikach użyj podkatalogów.",
    " Sector 0 will be used too, because the system starts reading there.":
        " Użyty będzie też sektor 0, bo od niego system zaczyna odczyt.",
    "The disk in the drive is not the one that was scanned.\n\nFormat it from scratch without "
    "scanning? Everything on it will be lost, and there will be no copy.":
        "W stacji jest inna dyskietka niż ta zeskanowana.\n\nSformatować ją od zera bez "
        "skanowania? Cała jej zawartość przepadnie, a kopii nie będzie.",
    "The disk is physically formatted, but a file system could not be created on it.\n\n{0}":
        "Dyskietka jest sformatowana fizycznie, ale nie udało się założyć na niej systemu "
        "plików.\n\n{0}",
    "The disk is formatted. Space for files: {0:.0f} KB, unused sectors: {1}.":
        "Dyskietka sformatowana. Miejsce na pliki: {0:.0f} KB, wyłączone sektory: {1}.",
    " Each track was refreshed with strong contrast, writes: {0}.":
        " Każda ścieżka odświeżona mocnym kontrastem: {0} zapisów.",
    "\n\nSectors that did not accept the FAT and were marked as unusable: {0}.":
        "\n\nSektory, które nie przyjęły tablicy FAT i zostały wyłączone: {0}.",
    "\n\nWarning: the check found errors in the system area (sectors {0}). Select sectors without "
    "them and format again.":
        "\n\nUwaga: kontrola wykryła błędy w obszarze systemowym (sektory {0}). Zaznacz pulę bez "
        "nich i sformatuj ponownie.",
    "\n\nWork was stopped before the result was checked. Scan the disk again.":
        "\n\nPracę przerwano przed sprawdzeniem wyniku. Zeskanuj dyskietkę ponownie.",
    "Revived sectors: {0}": "Ożywione sektory: {0}",
    "Good sectors written again: {0}": "Dobre sektory zapisane ponownie: {0}",
    "Still bad: {0}": "Nadal złe: {0}",
    "Working, but without their old contents: {0}": "Sprawne, ale bez dawnej treści: {0}",
    "Stopped before the end.": "Zatrzymano przed końcem.",
    "\nYou can repeat this with more rounds. If that does not help, there is probably dirt or a "
    "scratch in that spot. Clean the drive head and try again.":
        "\nMożesz powtórzyć z większą liczbą serii. Jeśli to nie pomoże, w tym miejscu jest brud "
        "albo rysa. Wyczyść głowicę stacji i spróbuj jeszcze raz.",
    "Repaired by rewriting: {0}": "Naprawione przez nadpisanie: {0}",
    "Repaired by formatting the track: {0}": "Naprawione przez formatowanie ścieżki: {0}",
    "Permanently damaged: {0}": "Trwale zepsute: {0}",
    "Rewriting did not help: {0}": "Nadpisanie nie pomogło: {0}",
    "Marked as unusable: {0}, moved with data: {1}":
        "Wyłączone z użycia: {0}, przeniesione z danymi: {1}",
    "Skipped because the contents are unknown: {0}": "Pominięte, bo treść nieznana: {0}",
    "\nThe drive wrote these sectors, but they do not hold data. Use \"Force mode\".":
        "\nStacja zapisała te sektory, ale nie trzymają one danych. Użyj „Tryb siłowy”.",
    "Working, but without their original contents: {0}":
        "Sprawne, ale bez oryginalnej treści: {0}",
    "Where should the files from the disk be saved?": "Gdzie zapisać pliki z dyskietki?",
    "Files saved: {0}.": "Zapisane pliki: {0}.",
    "\nIncomplete: {0}. Missing parts were filled with zeros; the list is in INCOMPLETE_FILES.txt.":
        "\nNiepełne: {0}. Brakujące miejsca wypełniono zerami, a lista jest w pliku "
        "NIEPELNE_PLIKI.txt.",
    "Extracted to {0}. {1}": "Wyodrębniono do {0}. {1}",
    "Raw disk image": "Surowy obraz dyskietki",
    "This file is not a complete 720 KB, 1.2 MB or 1.44 MB disk image.":
        "Ten plik nie jest pełnym obrazem dyskietki 720 KB, 1,2 MB ani 1,44 MB.",
    "Where should the image be saved?": "Gdzie zapisać obraz?",
    "Open IMG": "Otwórz IMG",
    "Image file: {0}": "Plik obrazu: {0}",
    "Image opened: {0}": "Otwarto obraz: {0}",
    " Unreadable sectors filled with zeros: {0}.": " Nieczytelne sektory wypełnione zerami: {0}.",
    "Image saved: {0}.{1}": "Zapisano obraz {0}.{1}",
    "Image saved.{0}": "Obraz zapisany.{0}",
    "Choose an image to write": "Wybierz obraz do nagrania",
    "Everything on the disk in drive {0} will be replaced with the image {1} ({2}).\n\nFormat the "
    "disk first?\n\nYes: format and write (new or damaged disk)\nNo: write only\nCancel: do "
    "nothing":
        "Cała zawartość dyskietki w stacji {0} zostanie zastąpiona obrazem {1} ({2}).\n\nCzy "
        "najpierw sformatować dyskietkę?\n\nTak: formatuj i nagraj (nowa albo uszkodzona "
        "dyskietka)\nNie: tylko nagraj\nAnuluj: nic nie rób",
    "After writing": "Po nagraniu",
    "Sectors that do not match the image: {0}. Use another disk.":
        "Sektory niezgodne z obrazem: {0}. Użyj innej dyskietki.",
    "The image was written. The verification read matches completely.":
        "Obraz nagrany. Odczyt kontrolny zgadza się w całości.",
    "Cannot compare: {0}": "Nie można porównać: {0}",
    "Sectors: {0}": "Sektory: {0}",
    "no differences": "brak różnic",

    # only in the version for Windows 95, 98 and Me
    "&Disk": "&Dyskietka",
    "&View": "&Widok",
    "&Select": "&Zaznacz",
    "&IMG and files": "&IMG i pliki",
    "&Help": "Pomo&c",
    "E&xit": "&Zakończ",
    "Zoom in\t+": "Powiększ\t+",
    "Zoom out\t-": "Pomniejsz\t-",
    "Whole map\t0": "Cała mapa\t0",
    "About...": "O programie...",
    "Refresh the surface with strong contrast": "Odśwież powierzchnię mocnym kontrastem",
    "Writes per track:": "Zapisów na ścieżkę:",
    "Selecting: click, Ctrl+click, drag, Shift+drag (whole tracks). + and - zoom, the right button moves "
    "the disk.":
        "Zaznaczanie: klik, Ctrl+klik, przeciąganie, Shift+przeciąganie (całe ścieżki). + i - powiększa, prawy "
        "przycisk przesuwa.",
    "Version {0} for Windows 95, 98 and Me\n\nhttps://github.com/bialasik/sloppy-doctor":
        "Wersja {0} dla Windows 95, 98 i Me\n\nhttps://github.com/bialasik/sloppy-doctor",
    "This version reads real drives only on Windows 95, 98 and Me. Here you can use the demo disk and IMG files.":
        "Ta wersja obsługuje prawdziwe stacje tylko w Windows 95, 98 i Me. Tutaj działa dyskietka demo i pliki IMG.",
    "The scan could not be saved in {0}. Nothing was written to the disk.":
        "Nie udało się zapisać skanu w {0}. Na dyskietce niczego nie zmieniono.",
    "The scan could not be saved in {0}. Check the free space.":
        "Nie udało się zapisać skanu w {0}. Sprawdź wolne miejsce.",
    "The file could not be written: {0}": "Nie udało się zapisać pliku: {0}",
    "The file could not be read: {0}": "Nie udało się odczytać pliku: {0}",
    "Files saved in {0} before the error stay there.": "Pliki zapisane w {0} przed błędem tam zostają.",
}
