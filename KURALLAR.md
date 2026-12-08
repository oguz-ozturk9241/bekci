# Bekçi kuralları

Bu dosya Bekçi'nin anayasasıdır. Yeni özellik eklenirken önce buraya bakılır.

## Amaç

Bekçi, bilgisayar güvenliğinde uzmanlaşan bir yapay zekâ olacak. Bilgisayarın normalini tanır, giriş kapılarını izler, tehdit bilgisiyle karşılaştırır ve kararı anlaşılır şekilde sahibine sunar.

## Asla yapmaz

1. Sormadan program kapatmaz, dosya silmez, cihaz veya bağlantı engellemez.
2. Dosyaların içeriğini, şifreleri, mesajları ve gezilen sayfaların içeriğini okumaz. Tek istisna aşağıdaki "Dar izin" bölümüdür.
3. Sahibinin verisini internete göndermez.
4. Sahibinin onayı olmadan internetten bilgi indirmez.
5. Onaysız bir davranışı "normal" diye öğrenmez.
6. Windows Defender'ı kapatmaz, güvenlik ayarlarını değiştirmez.
7. Gerçek zararlı dosya çalıştırmaz, zararlı kod üretmez.

## Dar izin: program yapısını okuma

Sahibi 2026-11-23 tarihinde şu izni verdi:

- Sadece İndirilenler klasörüne veya USB/harici sürücülere **yeni gelen** `.exe` ve `.dll` dosyaları okunur.
- Belge, fotoğraf, mesaj, şifre ve diğer dosya türleri okunmaz.
- Dosya salt okunur açılır. Çalıştırılmaz, değiştirilmez, silinmez, taşınmaz, dışarı gönderilmez.
- Dosyanın kendisi veya içinden metin saklanmaz. Sadece model puanı, dosya özeti (SHA-256) ve kısa sonuç saklanır.
- Okuma, ana Bekçi'den ayrı, süre sınırlı bir işlemde yapılır. Bozuk bir dosya Bekçi'yi düşüremez.
- Model sonucu kesin hüküm değildir. Karar sahibinindir.

## Davranış katmanı

Sahibi 2026-11-23 tarihinde bu katmanı başlattı. Sadece izler ve sorar:

- **Kalıcılık:** Başlangıç kayıtları, Başlangıç klasörü, zamanlanmış görevler ve servisler okunur. Sadece ad ve program yolu saklanır, komut argümanları saklanmaz.
- **İşlem zinciri:** Hangi programın hangisini açtığına bakılır. PowerShell komut satırı sadece bellekte "gizlenmiş komut var mı" diye kontrol edilir, saklanmaz.
- **Toplu program değişimi:** Program klasörlerindeki `.exe` ve `.dll` dosyalarının sadece adı, boyutu ve tarihi izlenir. İçleri açılmaz.
- Bu sinyaller kesin hüküm değildir. Hiçbir işlem kapatılmaz, kayıt veya dosya değiştirilmez.

## Sormadan yapabilir

- Çalışan programların davranış özetini okumak
- Takılı cihazları ve sürücüleri listelemek
- Harici sürücülerde dosya adlarına ve türlerine bakmak
- Programların bağlandığı adresleri kaydetmek
- İndirilen dosyanın nereden geldiği bilgisini okumak
- Her gün kendi kayıtlarıyla yeniden eğitilmek

## Mutlaka sorar

- Yeni bir cihaz veya sürücü bağlandığında
- Güvenilen sürücüye yeni çalıştırılabilir dosya eklendiğinde
- İnternetten yeni tehdit bilgisi indirmeden önce
- Bir davranışı normal kabul etmeden önce
- İleride eklenecek her engelleme işleminden önce

## Bilgi kaynakları

Sadece bu listedeki kaynaklardan öğrenir. Yeni kaynak eklemek sahibinin kararıdır.

| Kaynak | Ne verir | Durum |
|---|---|---|
| abuse.ch Feodo Tracker | Bilinen kötü sunucu adresleri | Onayla indirilir |

## Kim neyi yapar

- **Kod:** Kesin kurallar, listeler, sınırlar, kayıt.
- **Yapay zekâ modeli:** "Bu davranış normal mi?" tahmini.
- **Sahibi:** Son karar ve eğitim etiketleri.

## Eğitim

- İlk 1 gün normal öğrenilir, program davranışı için alarm verilmez. İlk haftalarda yanlış alarm olabilir.
- "Bu normal" kararı o ana kadarki kayıtları eğitime sokar. Kalıcı körlük vermez: program, normal eşiğin 3 katını ve onaylanan sapmanın 1,5 katını aşarsa yine sorulur, bu kayıt onaysız öğrenilmez.
- "Şüpheli" kararı kaydı eğitimden çıkarır.
- Gelecek sürümde bu kararlar "iyi / kötü" etiketi olarak ikinci modeli eğitecek.
