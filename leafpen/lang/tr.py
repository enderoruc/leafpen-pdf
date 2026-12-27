"""Turkish translations. Keys are the English source strings used with `tr()`."""

MESSAGES = {
    # --- core: documents ---
    "Wrong password.": "Parola yanlış.",
    "This PDF is password protected.": "Bu PDF parola korumalı.",
    "Could not write the file; another program may be using it.":
        "Dosyaya yazılamadı; başka bir program tarafından kullanılıyor olabilir.",
    "Could not open the PDF; the file is damaged or not a PDF. ({error})":
        "PDF açılamadı; dosya bozuk ya da PDF değil. ({error})",
    "The PDF has no pages.": "PDF hiç sayfa içermiyor.",
    "This page has pending redaction marks; editing text would apply them too. Remove those marks first.":
        "Bu sayfada uygulanmamış karartma (redaksiyon) işaretleri var; metin düzenlemek onları da uygular. "
        "Önce o işaretleri kaldırın.",
    "The text does not fit on the page. Choose a smaller size or a higher position.":
        "Metin sayfaya sığmıyor. Daha küçük punto ya da daha yukarıda bir konum seçin.",
    "The image file could not be read.": "Görsel dosyası okunamadı.",
    "All pages cannot be deleted; a PDF must keep at least one page.":
        "Tüm sayfalar silinemez; PDF en az bir sayfa içermelidir.",
    "Could not open the PDF to insert: {error}": "Eklenecek PDF açılamadı: {error}",
    "The selected file is not a PDF.": "Seçilen dosya bir PDF değil.",
    "The PDF to insert is password protected; remove its password first.":
        "Eklenecek PDF parola korumalı; önce parolasını kaldırın.",

    # --- core: signing ---
    "INVALID: The signed content was modified or the signature is corrupted.":
        "GEÇERSİZ: İmzalanan içerik değiştirilmiş ya da imza bozuk.",
    "WARNING: The signature is intact, but changes that are not permitted were made after signing.":
        "UYARI: İmza sağlam, ancak imzadan sonra belgede izin verilmeyen değişiklikler yapılmış.",
    "VALID: The document has not changed since it was signed and the signer was verified.":
        "GEÇERLİ: Belge imzalandığından beri değişmemiş ve imzalayan doğrulandı.",
    "INTEGRITY OK: The document has not changed since it was signed, but the signer's certificate "
    "does not chain to a trusted root (e.g. self-signed).":
        "BÜTÜNLÜK SAĞLAM: Belge imzalandığından beri değişmemiş, ancak imzalayanın sertifikası "
        "güvenilir bir kök sertifikaya bağlanmıyor (ör. kendinden imzalı).",
    " Only permitted changes (form filling, additional signatures) were made after signing.":
        " İmzadan sonra yalnızca izin verilen değişiklikler (form doldurma, ek imza) yapılmış.",
    "Name cannot be empty.": "Ad soyad boş olamaz.",
    "Password must be at least 4 characters.": "Parola en az 4 karakter olmalı.",
    "Could not read the certificate file: {error}": "Sertifika dosyası okunamadı: {error}",
    "Could not open the certificate: wrong password or not a valid .p12/.pfx file.":
        "Sertifika açılamadı: parola yanlış ya da dosya geçerli bir .p12/.pfx değil.",
    "The certificate expired on {date}.": "Sertifikanın süresi {date} tarihinde dolmuş.",
    "Digitally signed by:": "Dijital olarak imzalayan:",
    "Date: {when}": "Tarih: {when}",
    "Reason: {reason}": "Neden: {reason}",
    "A password is required for this PDF.": "PDF parolası gerekli.",
    "Signing failed: {error}": "İmzalama başarısız: {error}",
    "Could not read the signatures: {error}": "İmzalar okunamadı: {error}",
    "The signature could not be verified: {error}": "İmza doğrulanamadı: {error}",
    "Field: {name}": "Alan: {name}",
    "Signer: {name}": "İmzalayan: {name}",
    "Issued by: {name}": "Sertifikayı veren: {name}",
    "Certificate validity: {start} – {end}": "Sertifika geçerlilik: {start} – {end}",
    "SHA-256 fingerprint: {fingerprint}": "SHA-256 parmak izi: {fingerprint}",
    "Cryptographic integrity: intact": "Kriptografik bütünlük: sağlam",
    "Cryptographic integrity: BROKEN": "Kriptografik bütünlük: BOZUK",
    "Trust chain: chains to Windows root certificates": "Güven zinciri: Windows kök sertifikalarına bağlanıyor",
    "Trust chain: does not chain to a trusted root": "Güven zinciri: bağlanmıyor",
    "Revocation (CRL/OCSP) check: not performed (working offline)":
        "İptal (CRL/OCSP) denetimi: yapılmadı (çevrimdışı çalışılıyor)",

    # --- main window ---
    "PDF documents (*.pdf)": "PDF belgeleri (*.pdf)",
    "Browse: drag across text to select it, drag elsewhere to scroll, Ctrl+wheel to zoom.":
        "Gezinme: metnin üzerinde sürükleyerek seçin, boş yerden sürükleyerek kaydırın, Ctrl+tekerlek ile "
        "yakınlaştırın.",
    "Add text: click where the text should start.": "Metin ekle: metnin başlayacağı yere tıklayın.",
    "Edit text: click the line you want to change.": "Metin düzenle: değiştirmek istediğiniz satıra tıklayın.",
    "Highlight: drag across the text to highlight.": "Vurgula: vurgulanacak metnin üzerinden sürükleyin.",
    "Image: draw or click where the image should go.":
        "Görsel: görselin yerleşeceği alanı çizin ya da tıklayın.",
    "Signature: draw or click where the signature should go.":
        "El imzası: imzanın yerleşeceği alanı çizin ya da tıklayın.",
    "Erase: click an annotation, stamp, note or form field to remove it.":
        "Sil: kaldırmak istediğiniz açıklamaya, damgaya, nota ya da form alanına tıklayın.",
    "Digital signature: draw or click where the signature should appear (Esc: cancel).":
        "Dijital imza: imzanın görüneceği alanı çizin ya da tıklayın (Esc: iptal).",
    "Verify signatures": "İmzaları doğrula",
    "Rotate left (selected pages)": "Sola döndür (seçili sayfalar)",
    "Rotate right (selected pages)": "Sağa döndür (seçili sayfalar)",
    "Move up": "Yukarı taşı",
    "Move down": "Aşağı taşı",
    "Delete selected pages": "Seçili sayfaları sil",
    "Pages": "Sayfalar",
    "Form fields": "Form alanları",
    "Open…": "Aç…",
    "Save": "Kaydet",
    "Save as…": "Farklı kaydet…",
    "Insert pages from another PDF…": "Başka PDF'den sayfa ekle…",
    "Save selected pages as a separate PDF…": "Seçili sayfaları ayrı PDF olarak kaydet…",
    "Print…": "Yazdır…",
    "Quit": "Çıkış",
    "Undo": "Geri al",
    "Redo": "Yinele",
    "Zoom in": "Yakınlaştır",
    "Zoom out": "Uzaklaştır",
    "Fit width": "Genişliğe sığdır",
    "Actual size": "Gerçek boyut",
    "My signatures…": "El imzalarım…",
    "Sign digitally…": "Dijital olarak imzala…",
    "Create new digital ID…": "Yeni dijital kimlik oluştur…",
    "About": "Hakkında",
    "Browse": "Gezin",
    "Add text": "Metin ekle",
    "Edit text": "Metin düzenle",
    "Highlight": "Vurgula",
    "Pen": "Kalem",
    "Image": "Görsel",
    "Signature": "El imzası",
    "Erase": "Sil",
    "&File": "&Dosya",
    "E&dit": "Dü&zen",
    "&View": "&Görünüm",
    "&Signatures": "İ&mzalar",
    "&Help": "&Yardım",
    "&Language": "&Dil",
    "System default": "Sistem dili",
    "Tools": "Araçlar",
    " Color ": " Renk ",
    " Width ": " Kalınlık ",
    "Untitled": "Adsız",
    "Page {page} / {total}": "Sayfa {page} / {total}",
    "{percent}%": "%{percent}",
    "“{name}” has unsaved changes. Do you want to save them?":
        "“{name}” dosyasında kaydedilmemiş değişiklikler var. Kaydetmek ister misiniz?",
    "Open PDF": "PDF aç",
    "Wrong password. This PDF is password protected. Enter the password:":
        "Parola yanlış. Bu PDF parola korumalı. Parolayı girin:",
    "This PDF is password protected. Enter the password:": "Bu PDF parola korumalı. Parolayı girin:",
    "Password": "Parola",
    "Could not read the file: {error}": "Dosya okunamadı: {error}",
    "This document contains digital signatures. If you edit and save it, the existing signatures "
    "will appear invalid.":
        "Bu belge dijital imza içeriyor. Değişiklik yapıp kaydederseniz mevcut imzalar geçersiz görünür.",
    "This document is digitally signed. In the file saved with your changes the existing signatures "
    "will appear invalid.\n\nUsing 'Save as' is recommended to keep the original signed file. Continue?":
        "Bu belge dijital olarak imzalanmış. Değişikliklerle kaydedilen dosyada mevcut imzalar geçersiz "
        "görünecek.\n\nÖzgün imzalı dosyayı korumak için 'Farklı kaydet' kullanmanız önerilir. "
        "Devam edilsin mi?",
    "Save as": "Farklı kaydet",
    "Could not save: {error}": "Kaydedilemedi: {error}",
    "Saved: {path}": "Kaydedildi: {path}",
    "PDF to insert": "Eklenecek PDF",
    "pages": "sayfalar",
    "{base}_page_{number}.pdf": "{base}_sayfa_{number}.pdf",
    "Save pages": "Sayfaları kaydet",
    "{count} page(s) saved: {path}": "{count} sayfa kaydedildi: {path}",
    "The printer could not be started.": "Yazıcı başlatılamadı.",
    "Delete {count} pages?": "{count} sayfa silinsin mi?",
    "Delete page {number}?": "{number}. sayfa silinsin mi?",
    "There is no editable text here. (Text on scanned pages is an image and cannot be edited.)":
        "Burada düzenlenebilir metin yok. (Taranmış sayfalardaki yazılar görüntüdür; düzenlenemez.)",
    "There is no annotation to erase here. Use Undo (Ctrl+Z) for added text and images.":
        "Burada silinecek açıklama yok. Eklenen metin ve görseller için Geri al'ı (Ctrl+Z) kullanın.",
    "Choose image": "Görsel seç",
    "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.heic *.heif)":
        "Görseller (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.heic *.heif)",
    "Digital ID created:\n{path}\n\nBack up this file and its password in a safe place.":
        "Dijital kimlik oluşturuldu:\n{path}\n\nBu dosyayı ve parolasını güvenli bir yerde yedekleyin.",
    "The document has existing signatures and unsaved changes. If you continue, the existing "
    "signatures will appear invalid. Continue?":
        "Belgede mevcut imzalar var ve kaydedilmemiş değişiklikler yapıldı. Devam ederseniz mevcut "
        "imzalar geçersiz görünecek. Devam edilsin mi?",
    "document": "belge",
    "{base}_signed.pdf": "{base}_imzali.pdf",
    "Save signed PDF": "İmzalı PDF'i kaydet",
    "Signed and saved: {path}": "İmzalandı ve kaydedildi: {path}",
    "Verification was performed on the saved version on disk (excluding unsaved changes).":
        "Doğrulama, diskteki kayıtlı sürüm üzerinde yapıldı (kaydedilmemiş değişiklikler hariç).",
    "Restart the application to apply the new language.":
        "Yeni dili uygulamak için uygulamayı yeniden başlatın.",
    "An unexpected error occurred.": "Beklenmeyen bir hata oluştu.",

    # --- panels ---
    "Apply form": "Formu uygula",
    "— none selected —": "— seçilmedi —",
    "(p. {page})": "(s. {page})",

    # --- dialogs ---
    "Choose color": "Renk seç",
    "Text:": "Metin:",
    "Size:": "Punto:",
    "New handwritten signature": "Yeni el imzası",
    "Clear": "Temizle",
    "Sign with your mouse, pen or touch screen:": "Fare, kalem ya da dokunmatik ekranla imzanızı atın:",
    "Draw": "Çiz",
    "Type": "Yaz",
    "Your full name": "Adınız Soyadınız",
    "Full name:": "Ad soyad:",
    "Font:": "Yazı tipi:",
    "Choose a scanned signature image (PNG/JPG).": "Taranmış imza görseli seçin (PNG/JPG).",
    "Make the paper background transparent": "Kâğıt arka planını şeffaf yap",
    "Choose image…": "Görsel seç…",
    "Signature image": "İmza görseli",
    "Images (*.png *.jpg *.jpeg *.bmp *.heic *.heif)": "Görseller (*.png *.jpg *.jpeg *.bmp *.heic *.heif)",
    "The image could not be read.": "Görsel okunamadı.",
    "Create a signature first.": "Önce bir imza oluşturun.",
    "My signatures": "El imzalarım",
    "New signature…": "Yeni imza…",
    "Delete": "Sil",
    "Select": "Seç",
    "Signatures are stored only on this computer.": "İmzalar yalnızca bu bilgisayarda saklanır.",
    "Delete signature": "İmzayı sil",
    "Delete the selected signature?": "Seçili imza silinsin mi?",
    "Select a signature or create a new one.": "Bir imza seçin ya da yeni imza oluşturun.",
    "New digital ID": "Yeni dijital kimlik",
    " year(s)": " yıl",
    "A self-signed certificate will be created. It proves the document has not changed since it was "
    "signed, but the other party will only see your identity as verified if they trust your "
    "certificate. For legally recognised signatures, use a .pfx/.p12 file from an authorised provider.":
        "Kendinden imzalı bir sertifika oluşturulur. Belgenin imzadan sonra değişmediğini kanıtlar; "
        "ancak karşı taraf kimliğinizi ancak sertifikanıza güvenirse doğrulanmış görür. "
        "Resmî geçerlilik (e-İmza/NES) için yetkili sağlayıcıdan aldığınız .pfx/.p12 dosyasını kullanın.",
    "Create and save…": "Oluştur ve kaydet…",
    "Full name*:": "Ad soyad*:",
    "Email:": "E-posta:",
    "Organization:": "Kurum:",
    "Password*:": "Parola*:",
    "Repeat password*:": "Parola (tekrar)*:",
    "Validity:": "Geçerlilik:",
    "Full name is required.": "Ad soyad gerekli.",
    "Passwords do not match.": "Parolalar eşleşmiyor.",
    "Save digital ID": "Dijital kimliği kaydet",
    "Digital ID (*.p12)": "Dijital kimlik (*.p12)",
    "Sign digitally": "Dijital olarak imzala",
    ".p12 / .pfx file": ".p12 / .pfx dosyası",
    "Browse…": "Gözat…",
    "Create new…": "Yeni oluştur…",
    "e.g. I approve the contract": "örn. Sözleşmeyi onaylıyorum",
    "Visible signature (draw an area on the page to place it)":
        "Görünür imza (sayfada alan çizerek yerleştir)",
    "Also show my handwritten signature": "El imzamı da göster",
    "First create a handwritten signature with Signatures › My signatures…":
        "Önce İmzalar › El imzalarım… ile bir el imzası oluşturun.",
    "Sign": "İmzala",
    "Digital ID:": "Dijital kimlik:",
    "Password:": "Parola:",
    "Reason:": "Neden:",
    "Location:": "Yer:",
    "Digital ID": "Dijital kimlik",
    "Digital ID (*.p12 *.pfx)": "Dijital kimlik (*.p12 *.pfx)",
    "Signature verification": "İmza doğrulama",
    "This document has no digital signatures.": "Bu belgede dijital imza yok.",
    "Signed at: {when}": "İmza zamanı: {when}",
    "unknown": "bilinmiyor",
    "An offline, free PDF editor and signer. No data ever leaves your computer.":
        "Çevrimdışı ve ücretsiz PDF düzenleyici ve imzalayıcı. Hiçbir veri bilgisayarınızdan çıkmaz.",
    "Open-source components used:": "Kullanılan açık kaynak bileşenler:",

    # --- core: search, redaction, bookmarks, layout, forms ---
    "A bookmark needs a title.": "Yer iminin bir başlığı olmalı.",
    "The crop area is too small.": "Kırpma alanı çok küçük.",
    "The crop area lies outside page {number}.": "Kırpma alanı {number}. sayfanın dışında kalıyor.",
    "Enter the watermark text.": "Filigran metnini girin.",
    "Enter at least one header or footer text.": "En az bir üstbilgi ya da altbilgi metni girin.",
    "The header or footer text does not fit on page {number}.":
        "Üstbilgi ya da altbilgi metni {number}. sayfaya sığmıyor.",
    "The paragraph does not fit on the page. Shorten the text or choose a smaller size.":
        "Paragraf sayfaya sığmıyor. Metni kısaltın ya da daha küçük punto seçin.",
    "The field needs a name.": "Alanın bir adı olmalı.",
    "Field names cannot contain a dot.": "Alan adları nokta içeremez.",
    "A field named \"{name}\" already exists.": "\"{name}\" adlı bir alan zaten var.",
    "Enter at least one option for the list.": "Liste için en az bir seçenek girin.",
    "The field area is too small.": "Alan çok küçük.",

    # --- main window: new tools and menus ---
    "Edit paragraph: click the paragraph you want to change.":
        "Paragraf düzenle: değiştirmek istediğiniz paragrafa tıklayın.",
    "Rectangle: drag to draw.": "Dikdörtgen: sürükleyerek çizin.",
    "Ellipse: drag to draw.": "Elips: sürükleyerek çizin.",
    "Line: drag from start to end.": "Çizgi: başlangıçtan bitişe sürükleyin.",
    "Arrow: drag from the tail to the tip.": "Ok: kuyruktan uca doğru sürükleyin.",
    "Note: click to add a sticky note, or click a note to edit it.":
        "Not: yapışkan not eklemek için tıklayın ya da düzenlemek için bir nota tıklayın.",
    "Stamp: draw or click where the stamp should go.": "Damga: damganın yerleşeceği alanı çizin ya da tıklayın.",
    "Redact: drag over the content to remove. Apply the marks with Document › Apply redactions.":
        "Karart: kaldırılacak içeriğin üzerine sürükleyin. İşaretleri Belge › Karartmaları uygula ile uygulayın.",
    "Crop: drag the area to keep (applies to the selected pages).":
        "Kırp: korunacak alanı sürükleyerek çizin (seçili sayfalara uygulanır).",
    "Form field: draw or click where the field should go.": "Form alanı: alanın yerleşeceği yeri çizin ya da tıklayın.",
    "Bookmarks": "Yer imleri",
    "Find…": "Bul…",
    "Export pages as images…": "Sayfaları görsel olarak dışa aktar…",
    "Reduce file size…": "Dosya boyutunu küçült…",
    "Apply redactions…": "Karartmaları uygula…",
    "Add watermark…": "Filigran ekle…",
    "Add header and footer…": "Üstbilgi ve altbilgi ekle…",
    "Remove crop (selected pages)": "Kırpmayı kaldır (seçili sayfalar)",
    "Edit line": "Satır düzenle",
    "Edit paragraph": "Paragraf düzenle",
    "Rectangle": "Dikdörtgen",
    "Ellipse": "Elips",
    "Line": "Çizgi",
    "Arrow": "Ok",
    "Note": "Not",
    "Stamp": "Damga",
    "Redact": "Karart",
    "Crop pages": "Sayfaları kırp",
    "Add form field": "Form alanı ekle",
    "&Comment": "&Yorum",
    "&Document": "&Belge",
    "Shapes": "Şekiller",
    "{count} area(s) are marked for redaction but not applied yet. The marked content is still in the file "
    "and can be read by anyone.\n\nApply the redactions before saving?":
        "{count} alan karartma için işaretlendi ama henüz uygulanmadı. İşaretli içerik hâlâ dosyanın içinde ve "
        "herkes tarafından okunabilir.\n\nKaydetmeden önce karartmalar uygulansın mı?",
    "{count} match(es) marked for redaction. Apply them with Document › Apply redactions.":
        "{count} eşleşme karartma için işaretlendi. Belge › Karartmaları uygula ile uygulayın.",
    "Add bookmark": "Yer imi ekle",
    "Bookmark title:": "Yer imi başlığı:",
    "Page {number}": "Sayfa {number}",
    "Rename bookmark": "Yer imini yeniden adlandır",
    "Delete the bookmark \"{title}\" and the bookmarks under it?":
        "\"{title}\" yer imi ve altındaki yer imleri silinsin mi?",
    "There are no redaction marks. Mark areas with the Redact tool or with Find › Mark all for redaction first.":
        "Karartma işareti yok. Önce Karart aracıyla ya da Bul › Tümünü karartma için işaretle ile alan işaretleyin.",
    "Permanently remove the text, images and drawings under {count} redaction mark(s)? The areas are filled "
    "with black. Once the file is saved this cannot be undone.":
        "{count} karartma işaretinin altındaki metin, görsel ve çizimler kalıcı olarak kaldırılsın mı? Alanlar "
        "siyahla doldurulur. Dosya kaydedildikten sonra bu işlem geri alınamaz.",
    "Redactions applied. Save the document to keep the result.":
        "Karartmalar uygulandı. Sonucu korumak için belgeyi kaydedin.",
    "Save compressed copy": "Sıkıştırılmış kopyayı kaydet",
    "{base}_compressed.pdf": "{base}_sikistirilmis.pdf",
    "Compressed copy saved:\n{path}\n\n{before} → {after} ({percent}% smaller)":
        "Sıkıştırılmış kopya kaydedildi:\n{path}\n\n{before} → {after} (%{percent} daha küçük)",
    "Compressed copy saved:\n{path}\n\nSize: {after}": "Sıkıştırılmış kopya kaydedildi:\n{path}\n\nBoyut: {after}",
    "PNG images (*.png)": "PNG görselleri (*.png)",
    "JPEG images (*.jpg)": "JPEG görselleri (*.jpg)",
    "Export pages as images": "Sayfaları görsel olarak dışa aktar",
    "{count} image(s) saved, e.g. {path}": "{count} görsel kaydedildi, ör. {path}",

    # --- panels: bookmarks, find, forms ---
    "Add": "Ekle",
    "Add a bookmark to the current page": "Geçerli sayfaya yer imi ekle",
    "Rename": "Yeniden adlandır",
    "No bookmarks. Use Add to bookmark the current page.":
        "Yer imi yok. Geçerli sayfayı yer imlerine eklemek için Ekle'yi kullanın.",
    "Find in document": "Belgede bul",
    "Previous (Shift+Enter)": "Önceki (Shift+Enter)",
    "Next (Enter)": "Sonraki (Enter)",
    "Mark all for redaction": "Tümünü karartma için işaretle",
    "Mark every match for redaction. Nothing is removed until you apply the redactions.":
        "Tüm eşleşmeleri karartma için işaretler. Karartmaları uygulayana kadar hiçbir şey kaldırılmaz.",
    "Close (Esc)": "Kapat (Esc)",
    "No matches": "Eşleşme yok",
    "{current} of {total}": "{current} / {total}",
    "Add field…": "Alan ekle…",
    "Draw a new form field on the page": "Sayfaya yeni bir form alanı çizin",

    # --- dialogs: new tools ---
    "Note text (leave empty to delete the note)": "Not metni (notu silmek için boş bırakın)",
    "Note text": "Not metni",
    "APPROVED": "ONAYLANDI",
    "REJECTED": "REDDEDİLDİ",
    "DRAFT": "TASLAK",
    "CONFIDENTIAL": "GİZLİ",
    "FINAL": "NİHAİ",
    "RECEIVED": "TESLİM ALINDI",
    "PAID": "ÖDENDİ",
    "COPY": "KOPYA",
    "FOR COMMENT": "GÖRÜŞE",
    "VOID": "İPTAL",
    "Color:": "Renk:",
    "Enter the stamp text.": "Damga metnini girin.",
    "New form field": "Yeni form alanı",
    "Text": "Metin",
    "Multi-line text": "Çok satırlı metin",
    "Checkbox": "Onay kutusu",
    "Drop-down list": "Açılır liste",
    "List box": "Liste kutusu",
    "One option per line": "Her satıra bir seçenek",
    "Options:": "Seçenekler:",
    "Type:": "Tür:",
    "Name:": "Ad:",
    "All pages ({count})": "Tüm sayfalar ({count})",
    "Current page ({number})": "Geçerli sayfa ({number})",
    "Selected pages ({count})": "Seçili sayfalar ({count})",
    "Watermark": "Filigran",
    "Angle:": "Açı:",
    "Opacity:": "Opaklık:",
    "Place behind the page content": "Sayfa içeriğinin arkasına yerleştir",
    "The text is shrunk if it does not fit on a page.": "Metin sayfaya sığmazsa küçültülür.",
    "Pages:": "Sayfalar:",
    "Header and footer": "Üstbilgi ve altbilgi",
    "Header, left:": "Üstbilgi, sol:",
    "Header, center:": "Üstbilgi, orta:",
    "Header, right:": "Üstbilgi, sağ:",
    "Footer, left:": "Altbilgi, sol:",
    "Footer, center:": "Altbilgi, orta:",
    "Footer, right:": "Altbilgi, sağ:",
    "Page {page} of {pages}": "Sayfa {page} / {pages}",
    "{page} is replaced with the page number, {pages} with the page count and {date} with today's date.":
        "{page} sayfa numarasıyla, {pages} sayfa sayısıyla, {date} bugünün tarihiyle değiştirilir.",
    "Margin:": "Kenar boşluğu:",
    "Reduce file size": "Dosya boyutunu küçült",
    "High quality (images up to 200 dpi)": "Yüksek kalite (görseller en fazla 200 dpi)",
    "Balanced (images up to 150 dpi)": "Dengeli (görseller en fazla 150 dpi)",
    "Smallest file (images up to 96 dpi)": "En küçük dosya (görseller en fazla 96 dpi)",
    "A compressed copy is saved as a new file; the open document is not changed. Images are resampled and "
    "re-compressed, fonts are reduced to the characters used, and unused data is removed.":
        "Sıkıştırılmış kopya yeni bir dosya olarak kaydedilir; açık belge değişmez. Görseller yeniden "
        "örneklenip sıkıştırılır, yazı tipleri kullanılan karakterlere indirgenir ve kullanılmayan veriler "
        "kaldırılır.",
    "The digital signatures in this document will not be valid in the compressed copy.":
        "Bu belgedeki dijital imzalar sıkıştırılmış kopyada geçerli olmayacak.",
    "Quality:": "Kalite:",
    "Save copy…": "Kopyayı kaydet…",
    "Format:": "Biçim:",
    "Resolution:": "Çözünürlük:",
    "Export…": "Dışa aktar…",

    # --- on-page text editing ---
    "Font": "Yazı tipi",
    "Size": "Punto",
    "Bold (Ctrl+B)": "Kalın (Ctrl+B)",
    "Italic (Ctrl+I)": "İtalik (Ctrl+I)",
    "Align left": "Sola hizala",
    "Center": "Ortala",
    "Align right": "Sağa hizala",
    "Justify": "İki yana yasla",
    "Line spacing": "Satır aralığı",
    "Apply (Ctrl+Enter)": "Uygula (Ctrl+Enter)",
    "Cancel (Esc)": "İptal (Esc)",
    "Drag to change the width": "Genişliği değiştirmek için sürükleyin",
    "Type the text. Ctrl+Enter or a click outside the box adds it; Esc cancels.":
        "Metni yazın. Ctrl+Enter ya da kutunun dışına tıklamak ekler; Esc iptal eder.",
    "Edit the line. Ctrl+Enter or a click outside the box applies it; Esc cancels. Leave it empty to delete "
    "the line.":
        "Satırı düzenleyin. Ctrl+Enter ya da kutunun dışına tıklamak uygular; Esc iptal eder. Satırı silmek "
        "için boş bırakın.",
    "Edit the paragraph. Ctrl+Enter or a click outside the box applies it; Esc cancels. Drag the blue handle "
    "to change the width.":
        "Paragrafı düzenleyin. Ctrl+Enter ya da kutunun dışına tıklamak uygular; Esc iptal eder. Genişliği "
        "değiştirmek için mavi tutamacı sürükleyin.",
    "The paragraph now overlaps the text below it. Make it shorter or wider, or undo with Ctrl+Z.":
        "Paragraf artık alttaki metnin üzerine taşıyor. Kısaltın ya da genişletin veya Ctrl+Z ile geri alın.",

    # --- select tool and properties bar ---
    "Select: click a shape, stamp, note, image, form field or paragraph to move, resize or restyle it.":
        "Seç: taşımak, boyutlandırmak ya da biçimini değiştirmek için bir şekle, damgaya, nota, görsele, form "
        "alanına veya paragrafa tıklayın.",
    "Properties": "Özellikler",
    "New items:": "Yeni öğeler:",
    "Selected {kind}:": "Seçili {kind}:",
    " Fill ": " Dolgu ",
    " Line ": " Çizgi ",
    " Opacity ": " Opaklık ",
    "Fill color of rectangles and ellipses": "Dikdörtgen ve elipslerin dolgu rengi",
    "No fill": "Dolgu yok",
    "Choose fill color…": "Dolgu rengi seç…",
    "Fill color": "Dolgu rengi",
    "Solid": "Düz",
    "Dashed": "Kesikli",
    "Drag to move, drag the handles to resize. Delete removes it; double-click edits it.":
        "Taşımak için sürükleyin, boyutlandırmak için tutamaçları sürükleyin. Delete siler; çift tıklama "
        "düzenler.",
    "This object cannot be moved here; you can change its color or delete it.":
        "Bu nesne burada taşınamaz; rengini değiştirebilir ya da silebilirsiniz.",
    "This object cannot be moved.": "Bu nesne taşınamaz.",
    "The object would be too small.": "Nesne çok küçük olur.",
    "This image cannot be moved or removed.": "Bu görsel taşınamaz ya da kaldırılamaz.",
    "paragraph": "paragraf",
    "image": "görsel",
    "form field": "form alanı",
    "rectangle": "dikdörtgen",
    "ellipse": "elips",
    "line": "çizgi",
    "drawing": "çizim",
    "stamp": "damga",
    "note": "not",
    "text box": "metin kutusu",
    "highlight": "vurgu",
    "annotation": "açıklama",

    # --- note icons ---
    "Icon:": "Simge:",
    "Comment": "Yorum",
    "Help": "Yardım",
    "Key": "Anahtar",
    "Insertion mark": "Ekleme işareti",
    "Paragraph": "Paragraf",
    "New paragraph": "Yeni paragraf",

    # --- toolbar, zoom, recent files ---
    "Insert": "Ekle",
    "Zoom": "Yakınlaştırma",
    "Nothing selected": "Seçili öğe yok",
    "Open &recent": "&Son açılanlar",
    "No recent files": "Son açılan dosya yok",
    "Clear list": "Listeyi temizle",
    "Recent files": "Son açılanlar",
    "The file no longer exists:\n{path}\n\nIt was removed from the list.":
        "Dosya artık yok:\n{path}\n\nListeden kaldırıldı.",

    # --- command palette ---
    "Command palette…": "Komut paleti…",
    "Find any command by typing part of its name": "Herhangi bir komutu adının bir kısmını yazarak bulun",
    "Type a command…": "Bir komut yazın…",
    "Not available now (open a document first).": "Şu anda kullanılamaz (önce bir belge açın).",

    # --- Explorer "Open with" ---
    "Show in “Open with” for PDF files": "PDF dosyaları için “Birlikte aç” listesinde göster",
    "Available in the packaged app (LeafpenPDF.exe).": "Paketlenmiş uygulamada (LeafpenPDF.exe) kullanılabilir.",
    "{name} now appears under Open with for PDF files. Your default PDF program is unchanged.":
        "{name} artık PDF dosyaları için Birlikte aç listesinde. Varsayılan PDF programınız değişmedi.",
    "{name} was removed from Open with.": "{name}, Birlikte aç listesinden kaldırıldı.",
    "Windows did not allow the change: {error}": "Windows bu değişikliğe izin vermedi: {error}",
    "Shortcut on the desktop": "Masaüstünde kısayol",
    "Shortcut in the Start menu": "Başlat menüsünde kısayol",
    "Shortcut created: {path}": "Kısayol oluşturuldu: {path}",
    "Shortcut removed.": "Kısayol kaldırıldı.",

    # --- tools: merge, split, images to PDF, passwords, repair ---
    "&Tools": "&Araçlar",
    "Merge PDFs…": "PDF'leri birleştir…",
    "Merge PDFs": "PDF'leri birleştir",
    "Merge…": "Birleştir…",
    "Split into separate PDFs…": "Ayrı PDF'lere böl…",
    "Split into separate PDFs": "Ayrı PDF'lere böl",
    "Split…": "Böl…",
    "Create PDF from images…": "Görsellerden PDF oluştur…",
    "Create PDF from images": "Görsellerden PDF oluştur",
    "Create PDF…": "PDF oluştur…",
    "Protect with password…": "Parolayla koru…",
    "Protect with password": "Parolayla koru",
    "Remove password…": "Parolayı kaldır…",
    "Save a copy without the password and permission restrictions":
        "Parola ve izin kısıtlamaları olmadan bir kopya kaydet",
    "Repair a damaged PDF…": "Bozuk bir PDF'i onar…",
    "Choose a different file name; the new file cannot replace the original.":
        "Farklı bir dosya adı seçin; yeni dosya orijinalin yerine kaydedilemez.",
    "Open it now?": "Şimdi açılsın mı?",
    "Choose at least two PDFs to merge.": "Birleştirmek için en az iki PDF seçin.",
    "Choose at least one image.": "En az bir görsel seçin.",
    "Could not open {name}; the file is damaged or not a PDF.": "{name} açılamadı; dosya bozuk ya da PDF değil.",
    "{name} is password protected. Open it and remove its password first.":
        "{name} parola korumalı. Önce dosyayı açıp parolasını kaldırın.",
    "This PDF is password protected. Open it and remove its password first.":
        "Bu PDF parola korumalı. Önce dosyayı açıp parolasını kaldırın.",
    "Could not read the image {name}.": "{name} görseli okunamadı.",
    "The file could not be recovered; too little of it is readable as a PDF.":
        "Dosya kurtarılamadı; PDF olarak okunabilen kısmı çok az.",
    "“{part}” is not a page range. Use for example 1-3, 5, 8-.":
        "“{part}” geçerli bir sayfa aralığı değil. Örneğin 1-3, 5, 8- şeklinde yazın.",
    "“{part}” is outside the document's pages (1–{count}).": "“{part}” belgenin sayfaları dışında (1–{count}).",
    "Enter at least one page range.": "En az bir sayfa aralığı girin.",
    "Set a password to open the file, or turn off at least one permission.":
        "Dosyayı açmak için bir parola belirleyin ya da en az bir izni kapatın.",
    "Add files…": "Dosya ekle…",
    "Add files": "Dosya ekle",
    "Remove": "Kaldır",
    "Drag files to change their order, or drop files from Explorer here.":
        "Sırayı değiştirmek için dosyaları sürükleyin ya da Gezgin'den buraya bırakın.",
    "{name} (open document)": "{name} (açık belge)",
    "Add a bookmark for each file": "Her dosya için bir yer imi ekle",
    "Images ({patterns})": "Görseller ({patterns})",
    "Same as the image": "Görselle aynı",
    "Automatic (follows the image)": "Otomatik (görsele göre)",
    "Portrait": "Dikey",
    "Landscape": "Yatay",
    "None": "Yok",
    "Small": "Küçük",
    "Large": "Büyük",
    "Page size:": "Sayfa boyutu:",
    "Orientation:": "Yönlendirme:",
    "Every page into its own file": "Her sayfa ayrı bir dosyaya",
    "A new file every": "Her",
    " pages": " sayfada bir yeni dosya",
    "Page ranges:": "Sayfa aralıkları:",
    "e.g. 1-3, 5, 8-": "örn. 1-3, 5, 8-",
    "Each range becomes a separate file; “8-” runs to the last page. The open document is not changed.":
        "Her aralık ayrı bir dosya olur; “8-” son sayfaya kadar gider. Açık belge değiştirilmez.",
    "The document has {count} page(s).": "Belgede {count} sayfa var.",
    "Printing": "Yazdırma",
    "Copying text and images": "Metin ve görselleri kopyalama",
    "Editing and organizing pages": "Düzenleme ve sayfaları yeniden sıralama",
    "Comments and filling in forms": "Yorumlar ve form doldurma",
    "Optional": "İsteğe bağlı",
    "A protected copy is saved as a new file; the open document is not changed. Keep the password in a safe "
    "place: it cannot be recovered.\n\nWithout a permissions password, restrictions cannot be lifted later, "
    "not even by you.":
        "Korumalı kopya yeni bir dosya olarak kaydedilir; açık belge değiştirilmez. Parolayı güvenli bir yerde "
        "saklayın: kurtarılamaz.\n\nİzin parolası belirlemezseniz kısıtlamalar daha sonra kaldırılamaz; siz de "
        "kaldıramazsınız.",
    "The digital signatures in this document will not be valid in the protected copy.":
        "Bu belgedeki dijital imzalar korumalı kopyada geçerli olmayacak.",
    "Password to open:": "Açma parolası:",
    "Repeat password:": "Parolayı tekrarla:",
    "Allow:": "İzin ver:",
    "Permissions password:": "İzin parolası:",
    "The passwords do not match.": "Parolalar eşleşmiyor.",
    "Save merged PDF": "Birleştirilmiş PDF'i kaydet",
    "{base}_merged.pdf": "{base}_birlesik.pdf",
    "Merged PDF saved:\n{path}": "Birleştirilmiş PDF kaydedildi:\n{path}",
    "Save PDF": "PDF'i kaydet",
    "PDF saved:\n{path}": "PDF kaydedildi:\n{path}",
    "{count} PDF file(s) saved in:\n{folder}": "{count} PDF dosyası şu klasöre kaydedildi:\n{folder}",
    "Save protected copy": "Korumalı kopyayı kaydet",
    "{base}_protected.pdf": "{base}_korumali.pdf",
    "Protected copy saved:\n{path}": "Korumalı kopya kaydedildi:\n{path}",
    "Save copy without password": "Parolasız kopyayı kaydet",
    "{base}_unlocked.pdf": "{base}_parolasiz.pdf",
    "A copy without the password and restrictions was saved:\n{path}":
        "Parola ve kısıtlamalar olmadan bir kopya kaydedildi:\n{path}",
    "PDF to repair": "Onarılacak PDF",
    "Save repaired PDF": "Onarılmış PDF'i kaydet",
    "{base}_repaired.pdf": "{base}_onarilmis.pdf",
    "Repaired PDF saved:\n{path}": "Onarılmış PDF kaydedildi:\n{path}",
    "The file's structure was damaged and has been rebuilt.": "Dosyanın yapısı bozulmuştu ve yeniden oluşturuldu.",
    "No structural damage was found; the file was rewritten cleanly.":
        "Yapısal bir bozulma bulunamadı; dosya temiz biçimde yeniden yazıldı.",
    "{count} page(s) recovered.": "{count} sayfa kurtarıldı.",
    "{count} unreadable page(s) could not be recovered and were left out.":
        "Okunamayan {count} sayfa kurtarılamadı ve dışarıda bırakıldı.",

    # --- start page ---
    "Good morning": "Günaydın",
    "Good afternoon": "İyi günler",
    "Good evening": "İyi akşamlar",
    "Hello, night owl": "Merhaba gece kuşu",
    "Drop a PDF here or pick a task": "Buraya bir PDF bırakın ya da bir işlem seçin",
    "Merge": "Birleştir",
    "Split": "Böl",
    "Images to PDF": "Görselden PDF",
    "Protect": "Şifrele",
    "No files yet. The PDFs you open will be waiting for you here.":
        "Henüz dosya yok. Açtığınız PDF'ler sizi burada bekleyecek.",
    "Today": "Bugün",
    "Yesterday": "Dün",
    "{date}, 1 page": "{date}, 1 sayfa",
    "{date}, {count} pages": "{date}, {count} sayfa",
    "Handwritten signature": "El yazısı imza",
    "Digital signature with a certificate": "Sertifikayla dijital imza",

    # --- appearance, reading colors and presentation ---
    "Theme": "Tema",
    "Same as Windows": "Windows ile aynı",
    "Forest": "Orman",
    "Paper": "Kağıt",
    "Midnight": "Gece mavisi",
    "Reading colors": "Okuma renkleri",
    "Normal colors": "Normal renkler",
    "Night": "Gece",
    "Sepia": "Sepya",
    "Present": "Sunum",
    "Show the pages full screen, with a laser pointer (L)": "Sayfaları tam ekran gösterir; lazer işaretçi için L",
    "Presentation": "Sunum",
    "Go to page {page}": "{page}. sayfaya git",
    "Arrows or click: turn pages  ·  L: laser pointer  ·  B: black screen  ·  Esc: exit":
        "Oklar veya tıklama: sayfa çevir  ·  L: lazer işaretçi  ·  B: siyah ekran  ·  Esc: çıkış",
    "Falling leaves after signing": "İmzadan sonra yaprak animasyonu",

    # --- highlight colors, smart pen and stickers ---
    "Yellow": "Sarı",
    "Green": "Yeşil",
    "Blue": "Mavi",
    "Pink": "Pembe",
    "Orange": "Turuncu",
    "Your color": "Sizin renginiz",
    "Another color…": "Başka renk…",
    "Highlight color": "Vurgu rengi",
    "Pen: draw freely. Hold still at the end to turn the stroke into a clean shape.":
        "Kalem: serbestçe çizin. Çizgiyi düzgün şekle çevirmek için sonunda kısa süre basılı bekleyin.",
    "Sticker: draw or click where the sticker should go.":
        "Çıkartma: gelmesini istediğiniz yere tıklayın ya da alan çizin.",
    "Sticker": "Çıkartma",
    "sticker": "çıkartma",
    "Stickers": "Çıkartmalar",
    "Star": "Yıldız",
    "Heart": "Kalp",
    "Check mark": "Onay işareti",
    "Cross mark": "Çarpı işareti",
    "Question mark": "Soru işareti",
    "Exclamation mark": "Ünlem işareti",
    "Smiley": "Gülen yüz",
    "Thinking face": "Düşünen yüz",
    "Thumbs up": "Başparmak yukarı",
    "Lightbulb": "Ampul",
    "Flag": "Bayrak",
    "Fire": "Ateş",
    "Trophy": "Kupa",
    "Leaf": "Yaprak",
    "Pointing arrow": "Gösteren ok",
    "My stamps": "Damgalarım",
    "Save this stamp": "Bu damgayı kaydet",
    "Stamps you save appear here.": "Kaydettiğiniz damgalar burada görünür.",
    "Stamp preview": "Damga önizlemesi",

    # ==== tabs, text selection, recovery, links, replace, compare and batch processing ====

    # --- tabs ---
    "Open documents": "Açık belgeler",
    "Open another PDF": "Başka bir PDF aç",
    "Close tab": "Sekmeyi kapat",
    "Next tab": "Sonraki sekme",
    "Previous tab": "Önceki sekme",
    "Unsaved changes": "Kaydedilmemiş değişiklikler var",
    "“{name}” is open in another tab. Close that tab first, or choose a different file name.":
        "“{name}” başka bir sekmede açık. Önce o sekmeyi kapatın ya da farklı bir dosya adı seçin.",

    # --- text selection ---
    "Copy text": "Metni kopyala",
    "Select all text on the page": "Sayfadaki tüm metni seç",
    "Copy (not allowed by this PDF)": "Kopyala (bu PDF izin vermiyor)",
    "Copy": "Kopyala",
    "Search for this": "Bunu ara",
    "The permissions of this PDF do not allow copying its text.":
        "Bu PDF'nin izinleri metnin kopyalanmasına izin vermiyor.",
    "{count} character(s) copied.": "{count} karakter kopyalandı.",
    "There is no text on this page that can be selected. (Scanned pages are images.)":
        "Bu sayfada seçilebilecek metin yok. (Taranmış sayfalar görüntüdür.)",

    # --- recovery after a crash ---
    "Restore unsaved documents": "Kaydedilmemiş belgeleri geri yükle",
    "{name} closed unexpectedly last time. These documents had changes that were not saved.":
        "{name} son seferinde beklenmedik şekilde kapandı. Bu belgelerde kaydedilmemiş değişiklikler vardı.",
    "Unsaved documents": "Kaydedilmemiş belgeler",
    "Last change: {when}": "Son değişiklik: {when}",
    "The file was changed after that; the restored version opens as a separate document.":
        "Dosya daha sonra değiştirilmiş; geri yüklenen sürüm ayrı bir belge olarak açılır.",
    "Your files are not changed until you save.": "Siz kaydetmeden dosyalarınız değişmez.",
    "Restore": "Geri yükle",
    "Not now": "Şimdi değil",
    "Delete the unsaved changes of {count} document(s)? This cannot be undone.":
        "{count} belgenin kaydedilmemiş değişiklikleri silinsin mi? Bu işlem geri alınamaz.",
    "{name} (restored)": "{name} (geri yüklendi)",
    "There is not enough free disk space.": "Diskte yeterli boş alan yok.",
    "Your unsaved changes could not be backed up: {error}":
        "Kaydedilmemiş değişiklikleriniz yedeklenemedi: {error}",

    # --- links ---
    "Link": "Bağlantı",
    "Link: drag over the place that should become a link, or click a link to change it.":
        "Bağlantı: bağlantı olacak yeri sürükleyerek çizin ya da değiştirmek için bir bağlantıya tıklayın.",
    "Drag over the place that should become a link.": "Bağlantı olacak yeri sürükleyerek çizin.",
    "Go to page {number}": "{number}. sayfaya git",
    "This link opens a file or runs an action; it is blocked.":
        "Bu bağlantı bir dosya açıyor ya da bir işlem çalıştırıyor; engellendi.",
    "This link cannot be changed.": "Bu bağlantı değiştirilemiyor.",
    "Open link": "Bağlantıyı aç",
    "Copy link address": "Bağlantı adresini kopyala",
    "Copy address": "Adresi kopyala",
    "Open": "Aç",
    "Open this address in your browser?": "Bu adres tarayıcınızda açılsın mı?",
    "Write an email to this address?": "Bu adrese e-posta yazılsın mı?",
    "Site: {host}": "Site: {host}",
    "Web address": "Web adresi",
    "Web or email address:": "Web ya da e-posta adresi:",
    "Page in this document:": "Bu belgede bir sayfa:",
    " of {total}": " / {total}",
    "example.com or name@example.com": "ornek.com ya da ad@ornek.com",
    "Enter a web address (http, https) or an email address.": "Bir web adresi (http, https) ya da e-posta adresi girin.",
    "Add link": "Bağlantı ekle",
    "Edit link": "Bağlantıyı düzenle",
    "Add link…": "Bağlantı ekle…",
    "Edit link…": "Bağlantıyı düzenle…",
    "Remove link": "Bağlantıyı kaldır",

    # --- find and replace ---
    "Find and replace…": "Bul ve değiştir…",
    "Replace…": "Değiştir…",
    "Replace": "Değiştir",
    "Replace all": "Tümünü değiştir",
    "Replace with": "Yeni metin",
    "Replace this match and go to the next one": "Bu eşleşmeyi değiştirir ve sonrakine geçer",
    "{count} match(es) replaced.": "{count} eşleşme değiştirildi.",
    "{count} match(es) could not be replaced:": "{count} eşleşme değiştirilemedi:",
    "the new text does not fit on the line: {count}": "yeni metin satıra sığmıyor: {count}",
    "vertical or invisible text, form fields and comments: {count}":
        "dikey ya da görünmez metin, form alanları ve yorumlar: {count}",
    "the page has pending redaction marks: {count}": "sayfada uygulanmamış karartma işaretleri var: {count}",
    "other text on the page would change: {count}": "sayfadaki başka metinler de değişirdi: {count}",

    # --- comparing two PDFs ---
    "Compare two PDFs…": "İki PDF'yi karşılaştır…",
    "Show the differences between two PDFs side by side": "İki PDF arasındaki farkları yan yana gösterir",
    "Compare {name} with": "{name} ile karşılaştırılacak PDF",
    "First PDF to compare": "Karşılaştırılacak ilk PDF",
    "Second PDF to compare": "Karşılaştırılacak ikinci PDF",
    "Left page {left}, right page {right}": "Sol sayfa {left}, sağ sayfa {right}",
    "Page {page} (right)": "Sayfa {page} (sağ)",
    "Page {page} (left)": "Sayfa {page} (sol)",
    "Page {page}": "Sayfa {page}",
    "The page looks different": "Sayfanın görünümü farklı",
    "Page without text": "Metinsiz sayfa",
    "Comparison report": "Karşılaştırma raporu",
    "Left: {name}": "Sol: {name}",
    "Right: {name}": "Sağ: {name}",
    "“Added” means only in the right file, “removed” only in the left file.":
        "“Eklendi” yalnızca sağdaki dosyada, “Silindi” yalnızca soldaki dosyada olan demektir.",
    "Changed": "Değişti",
    "Added": "Eklendi",
    "Removed": "Silindi",
    "Looks different": "Görünüm farklı",
    "Page added": "Sayfa eklendi",
    "Page removed": "Sayfa silindi",
    "No differences found": "Fark bulunamadı",
    "Some pages have no text; they were compared by appearance only.":
        "Bazı sayfalarda metin yok; bunlar yalnızca görünümlerine göre karşılaştırıldı.",
    "{name}, page {page}": "{name}, sayfa {page}",
    "{kind}: {count}": "{kind}: {count}",
    "No matching page in this file": "Bu dosyada karşılığı olan sayfa yok",
    "Compared pages": "Karşılaştırılan sayfalar",
    "Compare: {left} and {right}": "Karşılaştırma: {left} ve {right}",
    "Comparing…": "Karşılaştırılıyor…",
    "Previous difference (Shift+F3)": "Önceki fark (Shift+F3)",
    "Next difference (F3)": "Sonraki fark (F3)",
    "Save report…": "Raporu kaydet…",
    "Differences": "Farklar",
    "Some pages have no text (for example scans). They were compared by appearance only.":
        "Bazı sayfalarda metin yok (örneğin taranmış sayfalar). Bunlar yalnızca görünümlerine göre karşılaştırıldı.",
    "Save report": "Raporu kaydet",
    "PDF files (*.pdf)": "PDF dosyaları (*.pdf)",
    "Building report…": "Rapor hazırlanıyor…",
    "Looking for differences…": "Farklar aranıyor…",
    "{index} of {count}": "{index} / {count}",
    "{name} comparison.pdf": "{name} karşılaştırma.pdf",
    "The report cannot replace one of the compared files. Choose another name.":
        "Rapor, karşılaştırılan dosyalardan birinin üzerine yazılamaz. Başka bir ad seçin.",
    "Compare": "Karşılaştır",
    "The comparison failed: {error}": "Karşılaştırma yapılamadı: {error}",
    "Differences: {count}": "Fark sayısı: {count}",
    "No differences": "Fark yok",
    "Could not save the report: {error}": "Rapor kaydedilemedi: {error}",

    # --- batch processing ---
    "Batch processing…": "Toplu işlem…",
    "Apply one action to many PDF files": "Birçok PDF dosyasına aynı işlemi uygular",
    "Batch processing": "Toplu işlem",
    "{count} image(s)": "{count} görsel",
    "The digital signatures are not valid in the new copy.": "Dijital imzalar yeni kopyada geçerli değil.",
    "Choose an output folder.": "Bir çıktı klasörü seçin.",
    "Choose an output folder that does not contain any of the source files.":
        "Kaynak dosyaların hiçbirini içermeyen bir çıktı klasörü seçin.",
    "Already small; the file was copied unchanged.": "Zaten küçük; dosya değiştirilmeden kopyalandı.",
    "Could not write the result: {error}": "Sonuç yazılamadı: {error}",
    "Could not process the file: {error}": "Dosya işlenemedi: {error}",
    "Processing stopped unexpectedly on this file.": "Bu dosyada işlem beklenmedik şekilde durdu.",
    "Could not create the output folder: {error}": "Çıktı klasörü oluşturulamadı: {error}",
    "Could not write to the output folder: {error}": "Çıktı klasörüne yazılamadı: {error}",
    "The background process could not be started.": "Arka plan işlemi başlatılamadı.",
    "Files": "Dosyalar",
    "Add folder…": "Klasör ekle…",
    "Include subfolders": "Alt klasörleri de ekle",
    "Progress": "İlerleme",
    "Open folder": "Klasörü aç",
    "Start": "Başlat",
    "Close": "Kapat",
    "Action:": "İşlem:",
    "Choose…": "Seç…",
    "Output folder:": "Çıktı klasörü:",
    "Add folder": "Klasör ekle",
    "Output folder": "Çıktı klasörü",
    "Working: {done} of {total}": "İşleniyor: {done} / {total}",
    "Cancelled": "İptal edildi",
    "Failed: {reason}": "Başarısız: {reason}",
    "Done": "Bitti",
    "Files are still being processed. Stop and close?": "Dosyalar hâlâ işleniyor. Durdurulup kapatılsın mı?",
    "File": "Dosya",
    "Status": "Durum",
    "Drop PDF files or folders here, or use the buttons below.":
        "PDF dosyalarını ya da klasörleri buraya bırakın veya aşağıdaki düğmeleri kullanın.",
    "Add watermark": "Filigran ekle",
    "Keep the password in a safe place: it cannot be recovered. Without a permissions password, "
    "restrictions cannot be lifted later.":
        "Parolayı güvenli bir yerde saklayın: kurtarılamaz. İzin parolası belirlemezseniz kısıtlamalar daha "
        "sonra kaldırılamaz.",
    "The images of each PDF go into their own folder.": "Her PDF'nin görselleri kendi klasörüne kaydedilir.",
    "The original files are not changed; existing files are never overwritten.":
        "Özgün dosyalar değiştirilmez; var olan dosyaların üzerine asla yazılmaz.",
    "No PDF files were found in the folder.": "Klasörde PDF dosyası bulunamadı.",
    "Add at least one PDF file.": "En az bir PDF dosyası ekleyin.",
    "Waiting": "Bekliyor",
    "Cancel": "İptal",
    "{done} done, {failed} failed, {cancelled} cancelled":
        "{done} tamamlandı, {failed} başarısız, {cancelled} iptal edildi",
    "{done} done, {failed} failed": "{done} tamamlandı, {failed} başarısız",
    "Leafpen output": "Leafpen çıktıları",
    "Working…": "İşleniyor…",
    # --- fun: menu, panel, gravity, invisible ink ---
    "F&un": "Eğ&lence",
    "Fun": "Eğlence",
    "Gravity, UV torch, your handwriting…": "Yerçekimi, UV feneri, el yazınız…",
    "Gravity": "Yerçekimi",
    "All letters fall down. Stir them, shake the window, put them back.":
        "Bütün harfler düşer. Karıştırın, pencereyi sallayın, sonra geri toplayın.",
    "Gravity: let the letters fall": "Yerçekimi: harfleri düşür",
    "All letters on the page fall down. Press G again to put them back.":
        "Sayfadaki bütün harfler düşer. Geri toplamak için yeniden G'ye basın.",
    "Gravity is on. G, Esc or Ctrl+Z puts every letter back. The document is not changed.":
        "Yerçekimi açık. G, Esc veya Ctrl+Z her harfi yerine koyar. Belge değişmez.",
    "Stir with the mouse  ·  Hold to gather, let go to throw  ·  Shake the window  ·  G: put it back":
        "Fareyle karıştırın  ·  Basılı tutup toplayın, bırakıp fırlatın  ·  Pencereyi sallayın  ·  G: geri "
        "topla",
    "There are no letters here that could fall. (On scanned pages the text is part of a picture.)":
        "Burada düşebilecek harf yok. (Taranmış sayfalarda yazı bir resmin parçasıdır.)",
    "Animation effects are switched off in Windows, and this is one big animation with a lot of movement. Play "
    "it anyway?":
        "Windows'ta animasyon efektleri kapalı; bu ise bol hareketli, büyük bir animasyon. Yine de oynatılsın "
        "mı?",
    "Invisible ink": "Görünmez mürekkep",
    "Hide a message on the page and find it with a UV torch.": "Sayfaya bir mesaj saklayın, UV feneriyle bulun.",
    "top secret": "çok gizli",
    "Invisible ink and UV torch": "Görünmez mürekkep ve UV feneri",
    "Leave a hidden message on the page and find it with a UV light":
        "Sayfaya gizli bir mesaj bırakın ve UV ışığıyla bulun",
    "UV torch": "UV feneri",
    "UV torch: move the light over the page. Esc switches it off.":
        "UV feneri: ışığı sayfanın üzerinde gezdirin. Esc kapatır.",
    "Nothing is hidden here yet. Choose Write or Draw and leave a message.":
        "Burada henüz gizli bir şey yok. Yaz veya Çiz'i seçip bir mesaj bırakın.",
    "Something is hidden on this page. Move the light over it.":
        "Bu sayfada gizli bir şey var. Işığı üzerinde gezdirin.",
    "Something is hidden on page {page}.": "{page}. sayfada gizli bir şey var.",
    "This PDF contains invisible ink. Click to see it in UV light (U).":
        "Bu PDF'te görünmez mürekkep var. UV ışığında görmek için tıklayın (U).",
    "This PDF contains invisible ink. Press U to look at it in UV light.":
        "Bu PDF'te görünmez mürekkep var. UV ışığında bakmak için U'ya basın.",
    "Look": "Bak",
    "Move the light over the page": "Işığı sayfanın üzerinde gezdirin",
    "Write": "Yaz",
    "Click on the page and type a secret message": "Sayfaya tıklayıp gizli bir mesaj yazın",
    "Draw with invisible ink": "Görünmez mürekkeple çizin",
    "Click a message or drawing to remove it": "Silmek için bir mesaja veya çizime tıklayın",
    "Size of writing and pen": "Yazı ve kalem kalınlığı",
    "Hidden, not secret": "Saklı ama korumasız",
    "Without a password the ink is only hidden: someone with technical tools can find it.\nClick to protect it "
    "with a password.":
        "Parola olmadan mürekkep yalnızca gizlidir: teknik araçları olan biri onu bulabilir.\nParolayla korumak "
        "için tıklayın.",
    "With password": "Parolalı",
    "What you write now can only be read with your password":
        "Şimdi yazdıklarınız yalnızca parolanızla okunabilir",
    "Locked ink: unlock…": "Kilitli mürekkep: aç…",
    "This page has invisible ink that needs a password": "Bu sayfada parola isteyen görünmez mürekkep var",
    "Unlock invisible ink": "Görünmez mürekkebin kilidini aç",
    "Password for invisible ink": "Görünmez mürekkep parolası",
    "Enter the password this ink was written with.": "Bu mürekkebin yazıldığı parolayı girin.",
    "What you write from now on is encrypted and can only be read with this password. Anyone can still see that "
    "something is hidden.\n\nKeep the password safe: without it nobody can bring the text back.":
        "Bundan sonra yazdıklarınız şifrelenir ve yalnızca bu parolayla okunabilir. Gizli bir şey olduğu yine "
        "de görülebilir.\n\nParolayı iyi saklayın: o olmadan yazıyı kimse geri getiremez.",
    "Password again:": "Parola (tekrar):",
    "Show password": "Parolayı göster",
    "The two passwords are different.": "İki parola birbirinden farklı.",
    "Write without a password from now on? What is already protected stays protected.":
        "Bundan sonra parolasız yazılsın mı? Daha önce korunanlar korunmaya devam eder.",
    "Remove all invisible ink…": "Tüm görünmez mürekkebi kaldır…",
    "Remove all invisible ink from this document, also what is protected with a password? ({count} page(s))":
        "Parolayla korunanlar da dahil, bu belgedeki tüm görünmez mürekkep kaldırılsın mı? ({count} sayfa)",
    "Invisible ink removed. Save the document to keep the result.":
        "Görünmez mürekkep kaldırıldı. Kalıcı olması için belgeyi kaydedin.",
    "The invisible ink on these pages is removed completely as well.":
        "Bu sayfalardaki görünmez mürekkep de tamamen kaldırılır.",
    "This document contains invisible ink. If you want to share the smaller copy, it is safer without "
    "it.\n\nLeave the invisible ink out of the copy?":
        "Bu belgede görünmez mürekkep var. Küçültülen kopyayı paylaşacaksanız mürekkepsiz olması daha "
        "güvenlidir.\n\nGörünmez mürekkep kopyaya alınmasın mı?",
    "Leafpen learns your letters and writes any text like you.":
        "Leafpen harflerinizi öğrenir ve her metni sizin gibi yazar.",
    "My handwriting…": "El yazım…",
    "Write each letter once, and Leafpen writes any text in your handwriting":
        "Her harfi bir kez yazın, Leafpen her metni sizin el yazınızla yazsın",
    "Write in my handwriting": "El yazımla yaz",
    "Your handwriting: click or draw where the text should go, or click a form field.":
        "El yazınız: metnin geleceği yere tıklayın ya da alan çizin; bir form alanına da tıklayabilirsiniz.",
    "Clip": "Klip",
    "Save the last seconds as a GIF, ready to share.": "Son saniyeleri paylaşıma hazır bir GIF olarak kaydedin.",
    "Save the last seconds as a GIF. If nothing was recorded, start recording now.":
        "Son saniyeleri GIF olarak kaydedin. Kayıt yoksa şimdi başlatır.",
    "Record the page view": "Sayfa görünümünü kaydet (video)",
    "Recording the page view. Ctrl+Shift+G stops and saves the last seconds.":
        "Sayfa görünümü kaydediliyor. Ctrl+Shift+G durdurur ve son saniyeleri kaydeder.",
    "{base}_clip": "{base}_klip",
    "There is too much invisible ink on this page.": "Bu sayfada çok fazla görünmez mürekkep var.",

    # --- fun: your handwriting ---
    "Drawing box for {letter}": "{letter} için çizim kutusu",
    "Clear this letter": "Bu harfi sil",
    "Write another version": "Bir başka biçimini yazın",
    "Your handwriting preview": "El yazınızın önizlemesi",
    "Write a few letters above and watch them appear here.":
        "Yukarıya birkaç harf yazın, burada belirmelerini izleyin.",
    "Your handwriting": "El yazınız",
    "Write each letter on the line, with a mouse, pen or finger. It is saved as you go, so you can stop and "
    "continue later.":
        "Her harfi fare, kalem veya parmakla çizginin üzerine yazın. Yazdıkça kaydedilir; ara verip sonra devam "
        "edebilirsiniz.",
    "Stored only on this computer.": "Yalnızca bu bilgisayarda saklanır.",
    "Next empty letter": "Sıradaki boş harf",
    "The saved handwriting could not be read completely. A copy was kept as {name}.":
        "Kayıtlı el yazısı tam olarak okunamadı. Bir kopyası {name} adıyla saklandı.",
    "Small letters": "Küçük harfler",
    "Capital letters": "Büyük harfler",
    "Digits": "Rakamlar",
    "Punctuation": "Noktalama",
    "Try it": "Deneyin",
    "Hello, this is my own handwriting!": "Merhaba, bu benim kendi el yazım!",
    "Import…": "İçe aktar…",
    "Delete…": "Sil…",
    "{count} of {total} letters": "{total} harften {count} tanesi",
    "Still to write: {letters}": "Yazılacaklar: {letters}",
    "All letters and digits are written.": "Bütün harfler ve rakamlar yazıldı.",
    "The handwriting could not be saved: {error}": "El yazısı kaydedilemedi: {error}",
    "Export handwriting": "El yazısını dışa aktar",
    "Handwriting files (*.json)": "El yazısı dosyaları (*.json)",
    "Import handwriting": "El yazısını içe aktar",
    "This file does not contain usable handwriting.": "Bu dosyada kullanılabilir bir el yazısı yok.",
    "Replace your current handwriting with the one in this file?":
        "Şu anki el yazınız bu dosyadakiyle değiştirilsin mi?",
    "Delete handwriting": "El yazısını sil",
    "Delete your handwriting from this computer? This cannot be undone.":
        "El yazınız bu bilgisayardan silinsin mi? Bu işlem geri alınamaz.",
    "The handwriting could not be deleted: {error}": "El yazısı silinemedi: {error}",
    "Write in your handwriting": "Kendi el yazınızla yazın",
    "Type your text here": "Metninizi buraya yazın",
    "Your text": "Metniniz",
    "Blue-black": "Lacivert",
    "Black": "Siyah",
    "Red": "Kırmızı",
    "Join letters": "Harfleri birleştir",
    "Write it differently": "Farklı yazsın",
    "Largest size:": "En büyük punto:",
    "Ink:": "Mürekkep:",
    "Pen:": "Kalem:",
    "Slant:": "Eğiklik:",
    "Liveliness:": "Canlılık:",
    "Write them now…": "Şimdi yazın…",
    "Write on the page": "Sayfaya yaz",
    "Not written yet, so these are left out: {letters}": "Henüz yazılmadıkları için şunlar atlanıyor: {letters}",

    # --- fun: clips ---
    "Recording": "Kaydediliyor",
    "Stop": "Durdur",
    "Stop recording": "Kaydı durdur",
    "{seconds} s": "{seconds} sn",
    "That looked good. Share it?": "Güzel göründü. Paylaşmak ister misiniz?",
    "Preview of the clip": "Klibin önizlemesi",
    "Save clip…": "Klibi kaydet…",
    "Save clip": "Klibi kaydet",
    "Length:": "Süre:",
    "Last {seconds} seconds": "Son {seconds} saniye",
    "Trim the start": "Baştan kırp",
    "Blur the document's text": "Belgedeki yazıları bulanıklaştır",
    "Nobody can read what your document says, but the effect stays visible.":
        "Belgenizde ne yazdığı okunamaz, ama efekt görünmeye devam eder.",
    "Save GIF…": "GIF olarak kaydet…",
    "Making the GIF…": "GIF hazırlanıyor…",
    "Copy file": "Dosyayı kopyala",
    "Show in folder": "Klasörde göster",
    "Save GIF": "GIF olarak kaydet",
    "GIF images (*.gif)": "GIF görselleri (*.gif)",
    "Could not save the GIF: {error}": "GIF kaydedilemedi: {error}",
    "Saved: {name} ({size} MB)": "Kaydedildi: {name} ({size} MB)",
    "Copied": "Kopyalandı",

    # --- converting to and from Word, Excel and PowerPoint ---
    "PDF to Word": "PDF'den Word'e",
    "PDF to Excel": "PDF'den Excel'e",
    "Office to PDF": "Office'ten PDF'e",
    "Convert to Word…": "Word'e dönüştür…",
    "Convert to Excel…": "Excel'e dönüştür…",
    "Convert to Word": "Word'e dönüştür",
    "Convert to Excel": "Excel'e dönüştür",
    "Word, Excel or PowerPoint to PDF…": "Word, Excel veya PowerPoint'ten PDF'e…",
    "Make a Word document you can edit from this PDF": "Bu PDF'den düzenleyebileceğiniz bir Word belgesi yapar",
    "Put the tables of this PDF into an Excel workbook": "Bu PDF'deki tabloları bir Excel dosyasına aktarır",
    "Uses the Microsoft Office or LibreOffice on this computer; nothing is uploaded":
        "Bu bilgisayardaki Microsoft Office veya LibreOffice'i kullanır; hiçbir şey internete yüklenmez",
    "Page range": "Sayfa aralığı",
    "Sheets:": "Excel'de:",
    "One sheet for each table": "Her tablo için bir çalışma sayfası",
    "One sheet for each page": "Her PDF sayfası için bir çalışma sayfası",
    "Convert…": "Dönüştür…",
    "Text, headings, lists, tables and pictures become a document you can edit. Pages with a complicated design may "
    "look a little different.":
        "Yazılar, başlıklar, listeler, tablolar ve resimler düzenleyebileceğiniz bir belgeye dönüşür. Tasarımı "
        "karmaşık sayfalar biraz farklı görünebilir.",
    "The tables on the pages are found and become sheets. Amounts and dates become real numbers and dates you can "
    "calculate with.":
        "Sayfalardaki tablolar bulunup çalışma sayfalarına aktarılır. Tutarlar ve tarihler, hesap yapabileceğiniz "
        "gerçek sayı ve tarihler olur.",
    "The permissions of this PDF do not allow copying its text, so it cannot be converted.":
        "Bu PDF'in izinleri metnini kopyalamaya izin vermiyor, bu yüzden dönüştürülemez.",
    "Save as Word document": "Word belgesi olarak kaydet",
    "Save as Excel workbook": "Excel dosyası olarak kaydet",
    "Word documents (*.docx)": "Word belgeleri (*.docx)",
    "Excel workbooks (*.xlsx)": "Excel dosyaları (*.xlsx)",
    "This file already exists:\n{path}": "Bu dosya zaten var:\n{path}",
    "Do you want the text line by line in Excel instead?": "Bunun yerine metin satır satır Excel'e aktarılsın mı?",
    "There is no text on these pages.": "Bu sayfalarda metin yok.",
    "Converting {count} page(s)…": "{count} sayfa dönüştürülüyor…",
    "These pages are scans, that is pictures without text, so no table can be read from them.":
        "Bu sayfalar taranmış, yani metin içermeyen resimler; bu yüzden içlerinden tablo okunamıyor.",
    "No table was found on these pages.": "Bu sayfalarda tablo bulunamadı.",
    "No table was found in this PDF.": "Bu PDF'de tablo bulunamadı.",
    "This PDF is a scan: its pages are pictures without text. They were put into the document as pictures, and the "
    "text in them cannot be edited.":
        "Bu PDF taranmış bir belge: sayfaları metin içermeyen resimlerden oluşuyor. Belgeye resim olarak kondular ve "
        "içlerindeki yazılar düzenlenemez.",
    "Scanned pages: {pages}. They were put into the document as pictures, and the text in them cannot be edited.":
        "Taranmış sayfalar: {pages}. Belgeye resim olarak kondular ve içlerindeki yazılar düzenlenemez.",
    "Scanned pages: {pages}. They are pictures without text and were left out.":
        "Taranmış sayfalar: {pages}. Metin içermeyen resimler oldukları için atlandılar.",
    "Areas marked for redaction were not applied: their content is in the new file.":
        "Karartılmak üzere işaretlenen alanlar uygulanmadı: içerikleri yeni dosyada duruyor.",
    "Word document saved:\n{path}": "Word belgesi kaydedildi:\n{path}",
    "Excel workbook with {count} table(s) saved:\n{path}": "{count} tablo içeren Excel dosyası kaydedildi:\n{path}",
    "Excel workbook saved:\n{path}": "Excel dosyası kaydedildi:\n{path}",
    "Table {number}": "Tablo {number}",
    "There is not enough memory for this document.": "Bu belge için yeterli bellek yok.",
    "Could not convert the document: {error}": "Belge dönüştürülemedi: {error}",
    "The conversion stopped unexpectedly.": "Dönüştürme beklenmedik şekilde durdu.",
    "{count} table(s)": "{count} tablo.",
    "This is a scan: its text cannot be edited.": "Bu taranmış bir belge: metni düzenlenemez.",
    "{count} scanned page(s) cannot be edited.": "Taranmış {count} sayfa düzenlenemez.",
    "PDFs without a table are reported as failed.": "Tablo içermeyen PDF'ler başarısız olarak gösterilir.",
    "Scanned pages are put into the document as pictures; their text cannot be edited.":
        "Taranmış sayfalar belgeye resim olarak konur; yazıları düzenlenemez.",
    "Office files to PDF": "Office dosyalarını PDF yap",
    "Word, Excel and PowerPoint files ({patterns})": "Word, Excel ve PowerPoint dosyaları ({patterns})",
    "Converting to PDF: {name}": "PDF'e dönüştürülüyor: {name}",
    "Converted: {name}. Save it to keep the PDF.": "Dönüştürüldü: {name}. PDF'in kalması için kaydedin.",
    "Enter the password:": "Parolayı girin:",
    "This file is damaged or is not a real Office document.": "Bu dosya bozuk ya da gerçek bir Office belgesi değil.",
    "This is not a Word, Excel or PowerPoint file.": "Bu bir Word, Excel veya PowerPoint dosyası değil.",
    "This document is protected with a password.": "Bu belge parolayla korunuyor.",
    "This document is protected with a password. Only Microsoft Office can convert it; or remove the password first.":
        "Bu belge parolayla korunuyor. Onu yalnızca Microsoft Office dönüştürebilir; ya da önce parolasını kaldırın.",
    "The password is not correct.": "Parola doğru değil.",
    "The document could not be opened. It may be damaged.": "Belge açılamadı. Bozuk olabilir.",
    "The document could not be converted. It may be damaged.": "Belge dönüştürülemedi. Bozuk olabilir.",
    "There is nothing to print in this document.": "Bu belgede yazdırılacak bir şey yok.",
    "Microsoft Office could not be started.": "Microsoft Office başlatılamadı.",
    "The conversion took too long and was stopped. The document may be waiting for an answer: open it in its own "
    "program once and try again.":
        "Dönüştürme çok uzun sürdüğü için durduruldu. Belge bir soruya yanıt bekliyor olabilir: onu bir kez kendi "
        "programında açıp yeniden deneyin.",
    "To turn Word, Excel and PowerPoint files into PDF, Leafpen uses the Microsoft Office or LibreOffice on this "
    "computer, and neither was found. LibreOffice is free: libreoffice.org. Leafpen never uploads your documents to a "
    "website to convert them.":
        "Leafpen, Word, Excel ve PowerPoint dosyalarını PDF'e çevirmek için bu bilgisayardaki Microsoft Office'i veya "
        "LibreOffice'i kullanır; ikisi de bulunamadı. LibreOffice ücretsizdir: libreoffice.org. Leafpen, dönüştürmek "
        "için belgelerinizi asla bir internet sitesine yüklemez.",
}
