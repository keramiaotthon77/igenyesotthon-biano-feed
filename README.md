# Igényes Otthon — saját Biano XML feed

Shopify Admin GraphQL API → szűrés → Heureka-típusú UTF-8 XML → nyilvános GitHub Pages.
A program csak olvassa a Shopify termékadatait. Nem módosít árat, terméket, készletet,
sablont, rendelést vagy a meglévő Cortimex-szinkront. Nincs fizetős feed app.
A feedformátum szabványos, de az éles elfogadást az új Biano fiókban kell ellenőrizni.

## 1. Shopify – külön csak olvasó alkalmazás

A Shopify Dev Dashboardban hozz létre saját alkalmazást (például Igenyesotthon Biano Feed),
állítsd be a read_products hozzáférést, és telepítsd az Igényes Otthon boltba.
A Client ID és Client Secret az alkalmazás Settings oldalán található.
A kód futáskor automatikusan kér új access tokent. Ne küldd el a titkos értéket chatben,
és ne írj kulcsot fájlba vagy commitba. A másik készletszinkron app írható kulcsát ne használd.
Ha egy régi read-only admin token már rendelkezésre áll, a program azt is elfogadja.

## 2. GitHub

Settings → Secrets and variables → Actions → New repository secret:
- SHOPIFY_SHOP: a bolt tényleges abc.myshopify.com címe (nem a .hu domain)
- SHOPIFY_CLIENT_ID
- SHOPIFY_CLIENT_SECRET

Alternatívaként SHOPIFY_ACCESS_TOKEN (csak egy külön, olvasási jogosultságú token).
A kulcsok a GitHub Secrets tárhelyén maradnak. A nyilvános repo csak a kódot,
a nyilvános GitHub Pages pedig csak a kiválasztott termékek publikus XML-adatait tárolja.
Az előnézeti artifact nyilvános repóban más bejelentkezett felhasználók számára is elérhető.

Settings → Pages → Build and deployment → Source: GitHub Actions.

## 3. Első előnézet

Actions → Igényes Otthon – Biano XML → Run workflow → preview.
A futás eredményénél töltsd le a biano-preview artifactot, benne a termeklista.csv
és biano.xml fájllal. A szállítási idők hiányát a CSV megjelöli; ez még nem éles feed.

## 4. Szabályozás (config.json)

- minimum_price_huf: induláskor 5 000 Ft, javaslatként.
- maximum_items: 150 variáns, nem feltétlenül 150 különböző termék.
- include_keywords: induló termékkategóriák prioritási sorrendben.
- include_vendors / exclude_vendors: opcionális márkaszűrés (pontos név).
- preferred_vendor_groups: Easy Life és Duo Gift márkánként 20 fenntartott helyet kap, amennyiben van elegendő alkalmas változat. A kategóriakulcsszavak ezeknél nem kötelezők, de minden egyéb szűrés érvényes. A kézzel biano címkézett termékek elsőbbséget élveznek; a szabad helyek a normál prioritás szerint töltődnek fel.
- only_tagged: true esetén kizárólag a biano címkével ellátott termékek.
- biano címke: kategóriától független prioritás (az ár-, márka-, kizárási és készletszűrés marad).
- biano-kizar címke: mindig kizárja a terméket.
- stock_delivery_days: a saját raktáros termék valós, Biano szerinti rendelkezésre állási ideje napokban.
- vendor_delivery_days: márkánkénti kivétel, különösen Cortimex beszállítói készlet.
A null érték megerősítendő. Éles publikálás előtt töltsd ki a tényleges adatokat; ne tekintsük
a beszállítói készletet automatikusan azonnal elérhető saját raktárkészletnek.
A program kizárja a nulla/negatív készletet akkor is, ha a Shopify engedi a túleladást.
A Shopify alapdevizának HUF-nak, az áraknak bruttónak kell lenniük.

## 5. Élesítés

Ha az előnézet rendben van:
Actions → Run workflow → publish. A sikeres Pages deployment után az XML-cím:
https://keramiaotthon77.github.io/igenyesotthon-biano-feed/biano.xml

Ellenőrizd HTTPS-en megnyitva, majd add meg az Igényes Otthon Biano adminjában.
Az XML-ben minden változat stabil azonosítója a Shopify numerikus variant ID.
A későbbi Biano pixel product ID-jának ezzel kell egyeznie.
A kategória a Shopify productType, nem a Biano hivatalos kategóriafája;
első import után ellenőrizendő a Biano besorolása.

Ha működik az első publikálás, kapcsold be az automatikus frissítést:
Settings → Secrets and variables → Actions → Variables → New repository variable:
BIANO_ENABLED = true
A GitHub Actions naponta négyszer (00:35, 06:35, 12:35, 18:35 UTC) frissít.
A GitHub ütemezés esetenként késhet; nyilvános inaktív repository-kban 60 nap után
letilthatja az ütemezést, ezért időszakosan ellenőrizni kell az utolsó sikeres futást.
Hibás vagy üres feed nem kerül publikálásra; a legutolsó sikeres XML marad elérhető.
Ezért tartós hiba esetén a Bianón is érdemes felfüggeszteni a megjelenést.
A Biano kattintási költsége külön marad, az XML-generátor nem vásárol kreditet.

## Helyi teszt

python -m unittest -v
