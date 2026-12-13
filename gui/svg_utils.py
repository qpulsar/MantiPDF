import os
from xml.etree import ElementTree as ET
from qt_material import get_theme
import logging

logger = logging.getLogger("svg_utils")

def update_svg_colors(svg_path, theme_name):
    """SVG dosyasındaki renkleri tema rengine göre günceller.
    
    Args:
        svg_path (str): SVG dosyasının yolu
        theme_name (str): Tema adı (örn. 'dark_teal')
        
    Returns:
        str: Güncellenmiş SVG içeriği
    """
    try:
        # Tema adını doğru formatta kullan (get_theme fonksiyonu tema adını uzantısız bekliyor)
        # Eğer tema adı .xml uzantısı içeriyorsa, kaldır
        if theme_name.endswith('.xml'):
            theme_name = theme_name[:-4]
        
        # Tema dosyasının varlığını kontrol et
        import qt_material
        qt_material_path = qt_material.__path__[0]
        theme_file_path = os.path.join(qt_material_path, 'themes', f"{theme_name}.xml")
        
        if not os.path.exists(theme_file_path):
            return None
            
        # Tema verilerini al
        theme_data = get_theme(theme_name)
        if not theme_data or 'primaryColor' not in theme_data:
            return None
            
        # SVG dosyasını oku ve parse et
        tree = ET.parse(svg_path)
        root = tree.getroot()
        
        # secondary path elementini bul ve rengini güncelle
        secondary_path = root.find(".//*[@id='secondary']")
        if secondary_path is not None:
            # Tema rengini SVG fill özelliğine uygula
            primary_color = theme_data.get('primaryColor')
            if primary_color:
                secondary_path.set('style', f"fill: {primary_color};")
            else:
                logger.warning(f"Tema içinde 'primaryColor' bulunamadı: {theme_name}")

        # Güncellenmiş SVG'yi string olarak döndür
        return ET.tostring(root, encoding='unicode')

    except Exception as e:
        logger.error(f"SVG güncelleme hatası: {e}")
        return None

def get_themed_icon_path(original_icon_path, theme_name):
    """Belirli bir tema için ikon yolunu döndürür.
    Eğer tema için ikon yoksa None döndürür.
    
    Args:
        original_icon_path (str): Orijinal ikon dosyasının yolu
        theme_name (str): Tema adı
        
    Returns:
        str: Tema için ikon yolu veya None
    """
    if theme_name.endswith('.xml'):
        theme_name = theme_name[:-4]
        
    # Orijinal dosya adını ve dizinini al
    icon_dir = os.path.dirname(original_icon_path)
    icon_filename = os.path.basename(original_icon_path)
    
    # Tema dizini yolu
    theme_dir = os.path.join(icon_dir, theme_name)
    themed_icon_path = os.path.join(theme_dir, icon_filename)
    
    # Tema için ikon varsa yolunu döndür
    if os.path.exists(themed_icon_path):
        return themed_icon_path
    
    return None

def _user_icon_cache_dir():
    """Writable per-user directory for generated icons (bundled apps may be read-only)."""
    try:
        from PyQt6.QtCore import QStandardPaths
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    except Exception:
        base = ""
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".mantipdf", "cache")
    return os.path.join(base, "icons")


def _theme_primary_color(theme_name):
    try:
        import qt_material
        theme_file = os.path.join(qt_material.__path__[0], 'themes', f"{theme_name}.xml")
        if not os.path.exists(theme_file):
            return None
        data = get_theme(theme_name)
        return data.get('primaryColor') if data else None
    except Exception:
        return None


def _recolor_svg(svg_path, color):
    tree = ET.parse(svg_path)
    root = tree.getroot()
    secondary = root.find(".//*[@id='secondary']")
    if secondary is not None:
        secondary.set('style', f"fill: {color};")
    return ET.tostring(root, encoding='unicode')


def create_themed_icons(icons_dir, themes=None):
    """Creates recoloured icon copies for every theme that is still missing.

    Already generated themes are skipped, so this is cheap after the first run.
    Icons are written next to the originals when possible, otherwise into a
    per-user cache directory. Failures never propagate.
    """
    try:
        import qt_material
        themes_dir = os.path.join(qt_material.__path__[0], 'themes')
        all_themes = [t[:-4] for t in os.listdir(themes_dir) if t.endswith('.xml')]
    except Exception as e:
        logger.warning(f"qt_material themes not found: {e}")
        return
    if themes:
        all_themes = [t for t in all_themes if t in themes]

    try:
        svg_files = [f for f in os.listdir(icons_dir)
                     if f.endswith('.svg') and os.path.isfile(os.path.join(icons_dir, f))]
    except OSError as e:
        logger.warning(f"Icon directory not readable: {e}")
        return

    for theme_name in all_themes:
        # Already complete in the bundled dir or in the user cache?
        for root in (icons_dir, _user_icon_cache_dir()):
            tdir = os.path.join(root, theme_name)
            if os.path.isdir(tdir) and all(os.path.exists(os.path.join(tdir, f)) for f in svg_files):
                break
        else:
            color = _theme_primary_color(theme_name)
            if not color:
                continue
            for root in (icons_dir, _user_icon_cache_dir()):
                tdir = os.path.join(root, theme_name)
                try:
                    os.makedirs(tdir, exist_ok=True)
                    for f in svg_files:
                        target = os.path.join(tdir, f)
                        if not os.path.exists(target):
                            with open(target, 'w', encoding='utf-8') as fh:
                                fh.write(_recolor_svg(os.path.join(icons_dir, f), color))
                    break  # success
                except Exception as e:
                    logger.debug(f"Cannot write themed icons to {tdir}: {e}")


def get_icon_for_theme(icon_name, theme_name, icons_dir):
    """Belirli bir tema için ikon dosyasının tam yolunu döndürür.
    Eğer tema için özel ikon yoksa, orijinal ikonu döndürür.
    
    Args:
        icon_name (str): İkon dosyasının adı (örn. 'open.svg')
        theme_name (str): Tema adı
        icons_dir (str): İkonların bulunduğu ana dizin
        
    Returns:
        str: İkon dosyasının tam yolu
    """
    if theme_name.endswith('.xml'):
        theme_name = theme_name[:-4]
    
    # Bundled themed icon, then user cache, then the original icon
    for root in (icons_dir, _user_icon_cache_dir()):
        themed_icon_path = os.path.join(root, theme_name, icon_name)
        if os.path.exists(themed_icon_path):
            return themed_icon_path
    return os.path.join(icons_dir, icon_name)
