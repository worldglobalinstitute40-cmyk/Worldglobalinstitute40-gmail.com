# ویب سائٹ لائیو کرنے کا آسان طریقہ (اردو)

یہ مراحل موبائل یا کمپیوٹر دونوں سے ہو سکتے ہیں۔ کوئی کمانڈ لکھنے کی ضرورت نہیں۔

## مرحلہ 1 — Gmail App Password بنائیں (5 منٹ)
1. myaccount.google.com پر Worldglobalinstitute40@gmail.com سے لاگ ان کریں۔
2. Security میں جا کر **2-Step Verification** آن کریں۔
3. پھر سرچ میں "App passwords" لکھیں، نام "WGI Website" دیں اور Create دبائیں۔
4. جو 16 حروف کا پاس ورڈ ملے، اسے سنبھال کر رکھیں (کسی کو چیٹ میں نہ بھیجیں)۔

## مرحلہ 2 — GitHub پر کوڈ رکھیں (10 منٹ)
1. github.com پر مفت اکاؤنٹ بنائیں۔
2. New repository بنائیں، نام: wgi-academy (Private رکھیں)۔
3. "uploading an existing file" پر کلک کریں اور zip کھول کر **wgi-academy فولڈر کے اندر کی تمام فائلیں** اپ لوڈ کریں، پھر Commit دبائیں۔

## مرحلہ 3 — Render پر ایک کلک ڈیپلائے (10 منٹ)
1. render.com پر GitHub سے سائن اپ کریں اور کارڈ شامل کریں (اندازاً 14 ڈالر ماہانہ: ویب سائٹ + ڈیٹا بیس + فائل اسٹوریج)۔
2. **New → Blueprint** دبائیں اور wgi-academy ریپوزٹری منتخب کریں۔
3. Render چند خانے پوچھے گا، یہ بھریں:
   - **SUPERADMIN_INITIAL_PASSWORD**: آپ کا ایڈمن پاس ورڈ (کم از کم 8 حروف، حروف اور نمبر دونوں)
   - **SMTP_PASSWORD**: مرحلہ 1 والا 16 حروف کا App Password
   - **SITE_URL**: ابھی `https://wgi-academy.onrender.com` لکھیں
   - WhatsApp والے خانے ابھی خالی چھوڑ دیں
4. **Apply** دبائیں۔ 5 سے 10 منٹ میں ویب سائٹ لائیو ہو جائے گی۔

## مرحلہ 4 — پہلا لاگ ان
1. اپنی ویب سائٹ کھولیں → Log in۔
2. ای میل: Worldglobalinstitute40@gmail.com، پاس ورڈ: جو مرحلہ 3 میں رکھا۔
3. ای میل پر 6 ہندسوں کا کوڈ آئے گا، وہ درج کریں۔
4. Admin → Website Content میں لوگو، اپنی تصویر اور دستخط اپ لوڈ کریں۔
5. حفاظت کے لیے Render میں SUPERADMIN_INITIAL_PASSWORD والا خانہ اب حذف کر دیں۔

## اپنا ڈومین (اختیاری)
ڈومین خریدیں (مثلاً Namecheap یا GoDaddy)، Render میں Settings → Custom Domains میں شامل کریں، اور SITE_URL کو نئے ڈومین سے بدل دیں۔

## واٹس ایپ (بعد میں، اختیاری)
خودکار واٹس ایپ پیغامات کے لیے Meta WhatsApp Business API اکاؤنٹ اور منظور شدہ ٹیمپلیٹ چاہیے۔ تب تک ایڈمن کو اطلاعات ای میل پر ملتی رہیں گی۔
