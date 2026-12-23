"""Store a suite-wide interface language and load desktop translation catalogs."""

from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QSettings, QTranslator


INTERFACE_LANGUAGES = (
    ("en", "English"),
    ("es", "Español"),
    ("de", "Deutsch"),
    ("zh_CN", "简体中文"),
    ("zh_TW", "繁體中文"),
    ("he", "עברית"),
)
_LANGUAGE_CODES = {code for code, _ in INTERFACE_LANGUAGES}
_TRANSLATIONS = Path(__file__).resolve().parent.parent / "translations"
_LANGUAGE_KEY = "interface/language"


def interface_language():
    """Return the suite's saved language code, or an empty string for system default."""
    language = QSettings("VeniceAITools", "Suite").value(_LANGUAGE_KEY, "", str)
    return language if language in _LANGUAGE_CODES else ""


def set_interface_language(language):
    """Save a supported language code, or an empty string to follow the system."""
    if language != "" and language not in _LANGUAGE_CODES:
        raise ValueError(f"Unsupported interface language: {language}")
    QSettings("VeniceAITools", "Suite").setValue(_LANGUAGE_KEY, language)


def _system_language():
    for tag in QLocale.system().uiLanguages():
        locale = QLocale(tag)
        if locale.language() == QLocale.Language.Chinese:
            return "zh_TW" if locale.script() == QLocale.Script.TraditionalHanScript else "zh_CN"
        code = locale.name().partition("_")[0]
        if code in _LANGUAGE_CODES:
            return code
    return "en"


def install_translations(app, catalog):
    """Load a desktop app's catalogs and set its default locale before creating widgets."""
    language = interface_language() or _system_language()
    if language != "en":
        translator = QTranslator(app)
        if translator.load(f"{catalog}_{language}.qm", str(_TRANSLATIONS)):
            qt_translator = QTranslator(app)
            qt_path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
            if qt_translator.load(QLocale(language), "qtbase", "_", qt_path):
                app.installTranslator(qt_translator)
            app.installTranslator(translator)
        else:
            language = "en"
    locale = QLocale(language)
    QLocale.setDefault(locale)
    app.setLayoutDirection(locale.textDirection())
