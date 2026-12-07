# Mizu Order Messenger

Naya Shopify order aate hi uski detail (naam, items, total, address) WhatsApp template mein bhar deta hai.
Phir **Copy** karein, ya **WhatsApp par kholo** dabayein: customer ki chat message likhi hui khul jati hai, aap sirf Send dabayein.

## Chalane ka tareeqa (Windows)
1. [python.org](https://www.python.org/downloads/) se Python install karein. Install karte waqt **"Add Python to PATH"** zaroor tick karein.
2. Ye repo download karein (Code → Download ZIP) ya VS Code mein clone karein.
3. `Start Mizu Messenger.bat` par double-click karein (ya VS Code mein `MizuOrderMessenger.py` khol kar ▶ Run).
4. Settings mein store address daalein (jaise `mizupk.myshopify.com`), phir Client ID + Client Secret, ya purana `shpat_` token.

## Shopify permission
Shopify admin → Settings → Apps → Develop apps → Dev Dashboard mein app banayein.
Permissions: `read_orders`, `read_customers`. App ko store par install karein, phir uski Settings se Client ID aur Secret copy karein.

## Template ke placeholders
`{name}` `{number}` `{items}` `{total}` `{payment}` `{address}` `{phone}` `{city}`

## Note
`settings.json` (jismein aapka secret hota hai) `.gitignore` mein hai, wo GitHub par upload nahi hota.
