---
ad: guvenlik-testi
aciklama: Yetkili bir web uygulamasının güvenlik testi
mcp: hayir
---
## Sorular
- Hedefin adresi nedir?
- Bu hedefi test etmek için yazılı yetki var mı? Yetkiyi kim verdi?
- Hangi yollar, hesaplar ve sistemler kapsam dışı?
- Hedef production mı, test ortamı mı?
- Test hesabı var mı? Hesabın bilgisi server'da hangi dosyada?
- İstek hızı için üst sınır nedir?
- Veri değiştiren bir istek gönderilebilir mi? Hangi kayıtlarla?

## Sınırlar
- Yazılı yetki yoksa göreve başlama.
- Hedef dışındaki adreslere istek gönderme.
- Hizmeti yavaşlatan veya durduran istek gönderme.
- Başka kullanıcıların verisini okuma. Açığı en az veriyle kanıtla.
- Bulunan şifreyi, token'ı ve kişisel veriyi bulgu dosyasına yazma. Türünü ve yerini yaz.
- Kaynak kodu değiştirme.

## İş listesi
- [ ] Sayfaları, endpoint'leri ve sürümleri çıkar → bulgular/01-yuzey.md
- [ ] Kimlik doğrulama akışını test et → bulgular/02-kimlik.md
- [ ] Oturum ve token yönetimini test et → bulgular/03-oturum.md
- [ ] Yetkilendirmeyi test et: başka kullanıcının ve başka rolün verisi → bulgular/04-yetki.md
- [ ] Girdi doğrulamayı test et: SQL, komut ve şablon enjeksiyonu → bulgular/05-enjeksiyon.md
- [ ] Tarayıcı tarafını test et: XSS, CSRF, CORS ve güvenlik başlıkları → bulgular/06-tarayici.md
- [ ] Dosya yükleme ve dosya yolu işlemlerini test et → bulgular/07-dosya.md
- [ ] Server'ın dışarı istek attığı yerleri test et: SSRF ve webhook → bulgular/08-ssrf.md
- [ ] Hata mesajlarını, log'ları ve açık kalan ayarları incele → bulgular/09-sizinti.md
- [ ] Bağımlılıkları bilinen açıklara göre incele → bulgular/10-bagimlilik.md
- [ ] Bulguları yeniden dene ve önem derecesini ver → bulgular/11-dogrulama.md
