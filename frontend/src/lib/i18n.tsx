"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { getAppSettings, setUiLanguage, type UiLanguage } from "./settings";
import { localizeGameText } from "./api";

export interface LanguageOption {
  id: UiLanguage;
  nativeLabel: string;
  englishLabel: string;
}

export const UI_LANGUAGES: LanguageOption[] = [
  { id: "en", nativeLabel: "English", englishLabel: "English" },
  { id: "tr", nativeLabel: "Türkçe", englishLabel: "Turkish" },
  { id: "de", nativeLabel: "Deutsch", englishLabel: "German" },
  { id: "fr", nativeLabel: "Français", englishLabel: "French" },
  { id: "es", nativeLabel: "Español", englishLabel: "Spanish" },
  { id: "pt", nativeLabel: "Português", englishLabel: "Portuguese" },
  { id: "ru", nativeLabel: "Русский", englishLabel: "Russian" },
  { id: "ja", nativeLabel: "日本語", englishLabel: "Japanese" },
  { id: "zh-TW", nativeLabel: "繁體中文", englishLabel: "Traditional Chinese" },
];

const STORAGE_KEY = "poa_ui_language_v1";
const VALID_LANGS = new Set<string>(UI_LANGUAGES.map((l) => l.id));

const EN = {
  // Navigation & workspace tabs
  "nav.environments": "Environments",
  "nav.new_chat": "New chat",
  "nav.equipment": "Equipment",
  "nav.skills": "Skills",
  "nav.passive_tree": "Passive Tree",
  "nav.hide": "Hide",
  "nav.settings": "Settings",
  "nav.overlay": "Overlay",
  "nav.sync_pob": "Sync PoB2",
  "nav.import_build": "Import",
  "nav.build_memory": "Build Memory",
  "nav.paste_item": "Paste Item",

  // Empty build stage
  "empty.title": "Import a PoB2 or Mobalytics Build",
  "empty.open_tree": "Open PoE 2 Passive Tree",

  // Chat panel
  "chat.placeholder": "Ask a question, drag an item/node, or paste a PoB2 code...",
  "chat.analyzing": "Analyzing...",
  "chat.error_title": "This chat ran into an issue",
  "chat.error_body":
    "Long conversations can hit context limits or time out. Start a new chat in this environment to continue cleanly — your imported build and Build Memory stay intact.",
  "chat.start_new": "Start New Chat",
  "chat.send": "Send",
  "chat.stop": "Stop",

  // Chat toolbar
  "toolbar.label": "Chat tools",
  "toolbar.compare": "Compare item",
  "toolbar.compare_tip_build": "Compare an item with your equipped gear in PoB2",
  "toolbar.compare_tip_nobuild": "Show an item's exact stats",
  "toolbar.price": "Price check",
  "toolbar.price_tip": "Ask what an item is worth",
  "toolbar.price_prefill": "How much is this worth right now? ",
  "toolbar.trade": "Trade search",
  "toolbar.trade_tip": "Get a ready trade site link",
  "toolbar.trade_prefill": "Find me a trade search link for: ",
  "toolbar.passive_path": "Passive path",
  "toolbar.passive_path_tip": "Shortest way to a passive node",
  "toolbar.passive_path_prefill": "What is the shortest passive tree path to: ",
  "toolbar.undo_equipped": "Undo equipped ({count})",
  "toolbar.undo_tip": "Discard the items marked as equipped here",

  // Passive Tree canvas
  "tree.loading": "Loading PoE 2 Passive Tree (v1.0)...",
  "tree.zoom_in": "Zoom in",
  "tree.zoom_out": "Zoom out",
  "tree.center": "Center on build path",
  "tree.legend_build": "Build path: {count} nodes — click any node to ask",
  "tree.legend_empty": "Zoom, pan, and click any passive node to ask about it",
  "tree.click_attach": "Click to attach to chat",
  "tree.suggested_add": "Suggested Add",
  "tree.suggested_add_pts": "Suggested Add (+{pts} {unit})",
  "tree.suggested_remove": "Suggested Remove",
  "tree.allocated": "Allocated",
  "tree.pt_one": "pt",
  "tree.pt_many": "pts",
  "tree.nodes_count": "({count} nodes)",
  "tree.close_highlight": "Close highlight (Esc)",
  "tree.not_allocated": "Not allocated",
  "tree.link_pin": "Hover to highlight • Click to pin",
  "tree.link_unpin": "Click again to unpin",
  "tree.link_show": "Click to show on the passive tree",

  // Settings modal
  "settings.title": "Settings",
  "settings.subtitle": "Saved on this computer for the web app, CLI and MCP server",
  "settings.loading": "Loading settings...",
  "settings.language_title": "Interface Language",
  "settings.language_desc":
    "Changes menus, buttons, and tooltips across the workspace and overlay. Official PoE 2 item, skill, and passive names stay unchanged.",
  "settings.ai_cli_title": "AI CLI",
  "settings.ai_cli_desc": "Answers the chat and the overlay. Applies from your next message.",
  "settings.ai_cli_main": "Main CLI",
  "settings.ai_cli_fallback": "Fallback CLI",
  "settings.ai_cli_fallback_desc": "Takes over when the main one fails or runs out of quota.",
  "settings.ai_cli_none": "None",
  "settings.not_installed": "not installed",
  "settings.price_title": "Live price check",
  "settings.price_desc":
    "Lets the assistant look up current asking prices on the PoE 2 trade site. Off by default. Trade search links work either way.",
  "settings.risk": "Risk:",
  "settings.currently_on": "Currently on. Your choice is saved and stays until you change it.",
  "settings.currently_off": "Currently off. Your choice is saved and stays until you change it.",
  "settings.window_title": "Launch window",
  "settings.window_label": "Open in standalone window",
  "settings.window_desc":
    "When on, the shortcut opens Chrome or Edge without tabs or an address bar. Turn off to open in your default browser. Applies next time you launch the app.",
  "settings.updates_title": "Updates",
  "settings.check_updates": "Check for updates",
  "settings.checking": "Checking...",
  "settings.up_to_date": "Up to date",
  "settings.update": "Update",
  "settings.updating": "Updating...",
  "settings.restart": "Restart",
  "settings.restarting": "Restarting...",
  "settings.check": "Check",
  "settings.close": "Close",

  // Skills & Items
  "skills.guide_title": "Your guide's skills",
  "skills.requirements": "Support gem requirements:",
  "skills.drag_hint": "Drag or click a skill card to ask in chat",
  "item.if_removed": "If removed (PoB2)",
  "item.no_tier": "No tier",
  "item.empty_socket": "1 empty rune socket",
  "item.empty_sockets": "{count} empty rune sockets",
} as const;

export type TranslationKey = keyof typeof EN;
type TranslationTable = Partial<Record<TranslationKey, string>>;

const TRANSLATIONS: Record<UiLanguage, TranslationTable> = {
  en: EN,
  tr: {
    "nav.environments": "Ortamlar",
    "nav.new_chat": "Yeni sohbet",
    "nav.equipment": "Ekipman",
    "nav.skills": "Yetenekler",
    "nav.passive_tree": "Pasif Ağacı",
    "nav.hide": "Gizle",
    "nav.settings": "Ayarlar",
    "nav.overlay": "Overlay",
    "nav.sync_pob": "PoB2 Eşitle",
    "nav.import_build": "İçe Aktar",
    "nav.build_memory": "Build Hafızası",
    "nav.paste_item": "Eşya Yapıştır",
    "empty.title": "Bir PoB2 veya Mobalytics Build'i İçe Aktar",
    "empty.open_tree": "PoE 2 Pasif Ağacını Aç",
    "chat.placeholder": "Soru sor, eşya/node sürükle veya PoB2 kodu yapıştır...",
    "chat.analyzing": "Analiz ediliyor...",
    "chat.error_title": "Bu sohbette bir sorun oluştu",
    "chat.error_body":
      "Uzun sohbetler bağlam sınırına takılabilir veya zaman aşımına uğrayabilir. Temiz devam etmek için bu ortamda yeni bir sohbet aç — build'in ve Build Hafızası korunur.",
    "chat.start_new": "Yeni Sohbet Aç",
    "chat.send": "Gönder",
    "chat.stop": "Durdur",
    "toolbar.label": "Sohbet araçları",
    "toolbar.compare": "Eşya karşılaştır",
    "toolbar.compare_tip_build": "Bir eşyayı PoB2'deki takılı ekipmanınla karşılaştır",
    "toolbar.compare_tip_nobuild": "Bir eşyanın kesin statlarını göster",
    "toolbar.price": "Fiyat kontrolü",
    "toolbar.price_tip": "Bir eşyanın ne kadar ettiğini sor",
    "toolbar.price_prefill": "Bu eşya şu an ne kadar eder? ",
    "toolbar.trade": "Trade araması",
    "toolbar.trade_tip": "Hazır trade sitesi linki al",
    "toolbar.trade_prefill": "Şunun için trade arama linki bul: ",
    "toolbar.passive_path": "Pasif yolu",
    "toolbar.passive_path_tip": "Bir pasif node'a en kısa yol",
    "toolbar.passive_path_prefill": "Şu pasif node'a en kısa yol nedir: ",
    "toolbar.undo_equipped": "Takılanları geri al ({count})",
    "toolbar.undo_tip": "Burada takıldı olarak işaretlenen eşyaları geri al",
    "tree.loading": "PoE 2 Pasif Ağacı (v1.0) yükleniyor...",
    "tree.zoom_in": "Yakınlaştır",
    "tree.zoom_out": "Uzaklaştır",
    "tree.center": "Build yoluna ortala",
    "tree.legend_build": "Build yolu: {count} node — sormak için herhangi bir node'a tıkla",
    "tree.legend_empty": "Yakınlaştır, kaydır ve sormak için herhangi bir pasif node'a tıkla",
    "tree.click_attach": "Sohbete eklemek için tıkla",
    "tree.suggested_add": "Ekleme Önerisi",
    "tree.suggested_add_pts": "Ekleme Önerisi (+{pts} {unit})",
    "tree.suggested_remove": "Çıkarma Önerisi",
    "tree.allocated": "Alınmış",
    "tree.pt_one": "puan",
    "tree.pt_many": "puan",
    "tree.nodes_count": "({count} node)",
    "tree.close_highlight": "Vurguyu kapat (Esc)",
    "tree.not_allocated": "Alınmamış",
    "tree.link_pin": "Vurgulamak için üzerine gel • Sabitlemek için tıkla",
    "tree.link_unpin": "Sabitlemeyi kaldırmak için tekrar tıkla",
    "tree.link_show": "Pasif ağaçta göstermek için tıkla",
    "settings.title": "Ayarlar",
    "settings.subtitle": "Bu bilgisayarda web uygulaması, CLI ve MCP sunucusu için kaydedilir",
    "settings.loading": "Ayarlar yükleniyor...",
    "settings.language_title": "Arayüz Dili",
    "settings.language_desc":
      "Çalışma alanı ve overlay'deki menüleri, butonları ve ipuçlarını değiştirir. Resmi PoE 2 eşya, skill ve pasif isimleri değişmez.",
    "settings.ai_cli_title": "Yapay Zeka CLI",
    "settings.ai_cli_desc": "Sohbeti ve overlay'i yanıtlar. Bir sonraki mesajdan itibaren geçerlidir.",
    "settings.ai_cli_main": "Ana CLI",
    "settings.ai_cli_fallback": "Yedek CLI",
    "settings.ai_cli_fallback_desc": "Ana CLI hata verdiğinde veya kotası dolduğunda devreye girer.",
    "settings.ai_cli_none": "Yok",
    "settings.not_installed": "kurulu değil",
    "settings.price_title": "Canlı fiyat kontrolü",
    "settings.price_desc":
      "Asistanın PoE 2 trade sitesindeki güncel fiyatları sorgulamasına izin verir. Varsayılan olarak kapalıdır. Trade arama linkleri her durumda çalışır.",
    "settings.risk": "Risk:",
    "settings.currently_on": "Şu an açık. Seçimin kaydedilir ve değiştirene kadar kalır.",
    "settings.currently_off": "Şu an kapalı. Seçimin kaydedilir ve değiştirene kadar kalır.",
    "settings.window_title": "Başlatma penceresi",
    "settings.window_label": "Bağımsız pencerede aç",
    "settings.window_desc":
      "Açıkken kısayol Chrome/Edge'i sekmesiz ve adres çubuksuz açar. Varsayılan tarayıcı için kapat. Bir sonraki açılışta geçerlidir.",
    "settings.updates_title": "Güncellemeler",
    "settings.check_updates": "Güncellemeleri kontrol et",
    "settings.checking": "Kontrol ediliyor...",
    "settings.up_to_date": "Güncel",
    "settings.update": "Güncelle",
    "settings.updating": "Güncelleniyor...",
    "settings.restart": "Yeniden Başlat",
    "settings.restarting": "Yeniden başlatılıyor...",
    "settings.check": "Kontrol Et",
    "settings.close": "Kapat",
    "skills.guide_title": "Rehberindeki yetenekler",
    "skills.requirements": "Destek taşı gereksinimleri:",
    "skills.drag_hint": "Sohbette sormak için bir yetenek kartını sürükle veya tıkla",
    "item.if_removed": "Çıkarılırsa (PoB2)",
    "item.no_tier": "Kademesiz",
    "item.empty_socket": "1 boş rün yuvası",
    "item.empty_sockets": "{count} boş rün yuvası",
  },
  de: {
    "nav.environments": "Umgebungen",
    "nav.new_chat": "Neuer Chat",
    "nav.equipment": "Ausrüstung",
    "nav.skills": "Fertigkeiten",
    "nav.passive_tree": "Passivbaum",
    "nav.hide": "Ausblenden",
    "nav.settings": "Einstellungen",
    "nav.overlay": "Overlay",
    "nav.sync_pob": "PoB2 synchronisieren",
    "nav.import_build": "Importieren",
    "nav.build_memory": "Build-Speicher",
    "nav.paste_item": "Item einfügen",
    "empty.title": "PoB2- oder Mobalytics-Build importieren",
    "empty.open_tree": "PoE 2 Passivbaum öffnen",
    "chat.placeholder": "Frage stellen, Item/Knoten ziehen oder PoB2-Code einfügen...",
    "chat.analyzing": "Analysiere...",
    "chat.error_title": "In diesem Chat ist ein Fehler aufgetreten",
    "chat.error_body":
      "Lange Gespräche können Kontextlimits erreichen oder ablaufen. Starte einen neuen Chat in dieser Umgebung — dein Build und Build-Speicher bleiben erhalten.",
    "chat.start_new": "Neuen Chat starten",
    "chat.send": "Senden",
    "chat.stop": "Stopp",
    "toolbar.label": "Chat-Werkzeuge",
    "toolbar.compare": "Item vergleichen",
    "toolbar.compare_tip_build": "Item mit deiner ausgerüsteten Ausrüstung in PoB2 vergleichen",
    "toolbar.compare_tip_nobuild": "Genaue Werte eines Items anzeigen",
    "toolbar.price": "Preischeck",
    "toolbar.price_tip": "Fragen, was ein Item wert ist",
    "toolbar.price_prefill": "Wie viel ist das aktuell wert? ",
    "toolbar.trade": "Trade-Suche",
    "toolbar.trade_tip": "Fertigen Trade-Link erhalten",
    "toolbar.trade_prefill": "Finde mir einen Trade-Link für: ",
    "toolbar.passive_path": "Passiv-Pfad",
    "toolbar.passive_path_tip": "Kürzester Weg zu einem Passivknoten",
    "toolbar.passive_path_prefill": "Was ist der kürzeste Pfad im Passivbaum zu: ",
    "toolbar.undo_equipped": "Ausgerüstet rückgängig ({count})",
    "toolbar.undo_tip": "Hier als ausgerüstet markierte Items verwerfen",
    "tree.loading": "Lade PoE 2 Passivbaum (v1.0)...",
    "tree.zoom_in": "Vergrößern",
    "tree.zoom_out": "Verkleinern",
    "tree.center": "Auf Build-Pfad zentrieren",
    "tree.legend_build": "Build-Pfad: {count} Knoten — Knoten anklicken zum Fragen",
    "tree.legend_empty": "Zoomen, verschieben und Knoten anklicken zum Fragen",
    "tree.click_attach": "Klicken zum Anhängen an den Chat",
    "tree.suggested_add": "Empfohlen (Hinzufügen)",
    "tree.suggested_add_pts": "Hinzufügen (+{pts} {unit})",
    "tree.suggested_remove": "Empfohlen (Entfernen)",
    "tree.allocated": "Zugewiesen",
    "tree.pt_one": "Pkt",
    "tree.pt_many": "Pkt",
    "tree.nodes_count": "({count} Knoten)",
    "tree.close_highlight": "Markierung schließen (Esc)",
    "tree.not_allocated": "Nicht vergeben",
    "tree.link_pin": "Zeigen zum Hervorheben • Klicken zum Anheften",
    "tree.link_unpin": "Erneut klicken zum Lösen",
    "tree.link_show": "Klicken, um es im Passivbaum zu zeigen",
    "settings.title": "Einstellungen",
    "settings.subtitle": "Lokal gespeichert für Web-App, CLI und MCP-Server",
    "settings.loading": "Lade Einstellungen...",
    "settings.language_title": "Oberflächensprache",
    "settings.language_desc":
      "Ändert Menüs, Schaltflächen und Tooltips in Workspace und Overlay. Offizielle PoE 2 Namen bleiben unverändert.",
    "settings.ai_cli_title": "KI-CLI",
    "settings.ai_cli_main": "Haupt-CLI",
    "settings.ai_cli_fallback": "Fallback-CLI",
    "settings.ai_cli_none": "Keine",
    "settings.price_title": "Live-Trade-Preischeck",
    "settings.window_title": "Startfenster",
    "settings.window_label": "In eigenem App-Fenster öffnen",
    "settings.window_desc":
      "Öffnet Path of Assistant in einem eigenen Chrome/Edge-Fenster ohne Browser-Tabs.",
    "settings.updates_title": "Updates",
    "settings.check_updates": "Nach Updates suchen",
    "settings.close": "Schließen",
  },
  fr: {
    "nav.environments": "Environnements",
    "nav.new_chat": "Nouveau chat",
    "nav.equipment": "Équipement",
    "nav.skills": "Compétences",
    "nav.passive_tree": "Arbre passif",
    "nav.hide": "Masquer",
    "nav.settings": "Paramètres",
    "nav.overlay": "Overlay",
    "nav.sync_pob": "Synchro PoB2",
    "nav.import_build": "Importer",
    "nav.build_memory": "Mémoire du build",
    "nav.paste_item": "Coller un objet",
    "empty.title": "Importer un build PoB2 ou Mobalytics",
    "empty.open_tree": "Ouvrir l'arbre passif PoE 2",
    "chat.placeholder": "Posez une question, glissez un objet/nœud ou collez un code PoB2...",
    "chat.analyzing": "Analyse en cours...",
    "chat.error_title": "Ce chat a rencontré un problème",
    "chat.error_body":
      "Les longues conversations peuvent atteindre la limite de contexte. Démarrez un nouveau chat — votre build et votre mémoire sont conservés.",
    "chat.start_new": "Nouveau chat",
    "chat.send": "Envoyer",
    "chat.stop": "Arrêter",
    "toolbar.label": "Outils du chat",
    "toolbar.compare": "Comparer l'objet",
    "toolbar.compare_tip_build": "Comparer un objet avec votre équipement dans PoB2",
    "toolbar.compare_tip_nobuild": "Afficher les stats exactes d'un objet",
    "toolbar.price": "Prix",
    "toolbar.price_tip": "Demander la valeur d'un objet",
    "toolbar.price_prefill": "Combien vaut cet objet en ce moment ? ",
    "toolbar.trade": "Recherche Trade",
    "toolbar.trade_tip": "Obtenir un lien de recherche Trade prêt",
    "toolbar.trade_prefill": "Trouve-moi un lien de recherche Trade pour : ",
    "toolbar.passive_path": "Chemin passif",
    "toolbar.passive_path_tip": "Chemin le plus court vers un nœud passif",
    "toolbar.passive_path_prefill": "Quel est le chemin le plus court dans l'arbre passif vers : ",
    "toolbar.undo_equipped": "Annuler équipés ({count})",
    "toolbar.undo_tip": "Annuler les objets marqués comme équipés ici",
    "tree.loading": "Chargement de l'arbre passif PoE 2 (v1.0)...",
    "tree.zoom_in": "Zoomer",
    "tree.zoom_out": "Dézoomer",
    "tree.center": "Centrer sur le build",
    "tree.legend_build": "Build : {count} nœuds — cliquez sur un nœud pour demander",
    "tree.legend_empty": "Zoomez, déplacez et cliquez sur un nœud passif pour demander",
    "tree.click_attach": "Cliquer pour joindre au chat",
    "tree.suggested_add": "Ajout suggéré",
    "tree.suggested_add_pts": "Ajout suggéré (+{pts} {unit})",
    "tree.suggested_remove": "Retrait suggéré",
    "tree.allocated": "Alloué",
    "tree.pt_one": "pt",
    "tree.pt_many": "pts",
    "tree.nodes_count": "({count} nœuds)",
    "tree.close_highlight": "Fermer la surbrillance (Échap)",
    "tree.not_allocated": "Non alloué",
    "tree.link_pin": "Survoler pour surligner • Cliquer pour épingler",
    "tree.link_unpin": "Cliquer à nouveau pour détacher",
    "tree.link_show": "Cliquer pour afficher sur l'arbre passif",
    "settings.title": "Paramètres",
    "settings.subtitle": "Enregistré sur cet ordinateur pour l'application, le CLI et le serveur MCP",
    "settings.loading": "Chargement des paramètres...",
    "settings.language_title": "Langue de l'interface",
    "settings.language_desc":
      "Change les menus, boutons et infobulles dans l'espace de travail et l'overlay. Les noms officiels PoE 2 restent inchangés.",
    "settings.ai_cli_title": "CLI IA",
    "settings.ai_cli_main": "CLI principal",
    "settings.ai_cli_fallback": "CLI de secours",
    "settings.ai_cli_none": "Aucun",
    "settings.price_title": "Vérification des prix Trade en direct",
    "settings.window_title": "Fenêtre de lancement",
    "settings.window_label": "Ouvrir dans une fenêtre d'application dédiée",
    "settings.window_desc":
      "Ouvre Path of Assistant dans sa propre fenêtre Chrome/Edge sans onglets.",
    "settings.updates_title": "Mises à jour",
    "settings.check_updates": "Vérifier les mises à jour",
    "settings.close": "Fermer",
  },
  es: {
    "nav.environments": "Entornos",
    "nav.new_chat": "Nuevo chat",
    "nav.equipment": "Equipo",
    "nav.skills": "Habilidades",
    "nav.passive_tree": "Árbol pasivo",
    "nav.hide": "Ocultar",
    "nav.settings": "Ajustes",
    "nav.overlay": "Overlay",
    "nav.sync_pob": "Sincr. PoB2",
    "nav.import_build": "Importar",
    "nav.build_memory": "Memoria del build",
    "nav.paste_item": "Pegar objeto",
    "empty.title": "Importar un build de PoB2 o Mobalytics",
    "empty.open_tree": "Abrir árbol pasivo de PoE 2",
    "chat.placeholder": "Haz una pregunta, arrastra un objeto/nodo o pega un código PoB2...",
    "chat.analyzing": "Analizando...",
    "chat.error_title": "Este chat tuvo un problema",
    "chat.error_body":
      "Las conversaciones largas pueden alcanzar el límite de contexto. Inicia un chat nuevo — tu build y memoria permanecen intactos.",
    "chat.start_new": "Nuevo chat",
    "chat.send": "Enviar",
    "chat.stop": "Detener",
    "toolbar.label": "Herramientas del chat",
    "toolbar.compare": "Comparar objeto",
    "toolbar.compare_tip_build": "Comparar un objeto con tu equipo en PoB2",
    "toolbar.compare_tip_nobuild": "Mostrar las estadísticas exactas de un objeto",
    "toolbar.price": "Precio",
    "toolbar.price_tip": "Preguntar cuánto vale un objeto",
    "toolbar.price_prefill": "¿Cuánto vale esto ahora mismo? ",
    "toolbar.trade": "Buscar en Trade",
    "toolbar.trade_tip": "Obtener un enlace listo para Trade",
    "toolbar.trade_prefill": "Encuéntrame un enlace de Trade para: ",
    "toolbar.passive_path": "Ruta pasiva",
    "toolbar.passive_path_tip": "Camino más corto a un nodo pasivo",
    "toolbar.passive_path_prefill": "¿Cuál es la ruta más corta en el árbol pasivo hasta: ",
    "toolbar.undo_equipped": "Deshacer equipados ({count})",
    "toolbar.undo_tip": "Descartar los objetos marcados como equipados aquí",
    "tree.loading": "Cargando árbol pasivo de PoE 2 (v1.0)...",
    "tree.zoom_in": "Acercar",
    "tree.zoom_out": "Alejar",
    "tree.center": "Centrar en el build",
    "tree.legend_build": "Build: {count} nodos — haz clic en un nodo para preguntar",
    "tree.legend_empty": "Haz zoom, desplaza y haz clic en cualquier nodo para preguntar",
    "tree.click_attach": "Clic para adjuntar al chat",
    "tree.suggested_add": "Añadir sugerido",
    "tree.suggested_add_pts": "Añadir sugerido (+{pts} {unit})",
    "tree.suggested_remove": "Quitar sugerido",
    "tree.allocated": "Asignado",
    "tree.pt_one": "pto",
    "tree.pt_many": "ptos",
    "tree.nodes_count": "({count} nodos)",
    "tree.close_highlight": "Cerrar resaltado (Esc)",
    "tree.not_allocated": "Sin asignar",
    "tree.link_pin": "Pasa el ratón para resaltar • Clic para fijar",
    "tree.link_unpin": "Haz clic de nuevo para soltar",
    "tree.link_show": "Haz clic para verlo en el árbol de pasivas",
    "settings.title": "Ajustes",
    "settings.subtitle": "Guardado en este equipo para la app web, CLI y servidor MCP",
    "settings.loading": "Cargando ajustes...",
    "settings.language_title": "Idioma de la interfaz",
    "settings.language_desc":
      "Cambia menús, botones e información emergente en la app y el overlay. Los nombres oficiales de PoE 2 no cambian.",
    "settings.ai_cli_title": "CLI de IA",
    "settings.ai_cli_main": "CLI principal",
    "settings.ai_cli_fallback": "CLI de respaldo",
    "settings.ai_cli_none": "Ninguno",
    "settings.price_title": "Consulta de precios en vivo",
    "settings.window_title": "Ventana de inicio",
    "settings.window_label": "Abrir en ventana de aplicación independiente",
    "settings.window_desc":
      "Abre Path of Assistant en su propia ventana de Chrome/Edge sin pestañas.",
    "settings.updates_title": "Actualizaciones",
    "settings.check_updates": "Buscar actualizaciones",
    "settings.close": "Cerrar",
  },
  pt: {
    "nav.environments": "Ambientes",
    "nav.new_chat": "Novo chat",
    "nav.equipment": "Equipamento",
    "nav.skills": "Habilidades",
    "nav.passive_tree": "Árvore Passiva",
    "nav.hide": "Ocultar",
    "nav.settings": "Configurações",
    "nav.overlay": "Overlay",
    "nav.sync_pob": "Sinc. PoB2",
    "nav.import_build": "Importar",
    "nav.build_memory": "Memória da Build",
    "nav.paste_item": "Colar Item",
    "empty.title": "Importar uma Build do PoB2 ou Mobalytics",
    "empty.open_tree": "Abrir Árvore Passiva do PoE 2",
    "chat.placeholder": "Faça uma pergunta, arraste um item/nó ou cole um código PoB2...",
    "chat.analyzing": "Analisando...",
    "chat.error_title": "Este chat encontrou um problema",
    "chat.error_body":
      "Conversas longas podem atingir o limite de contexto. Inicie um novo chat — sua build e memória continuam salvas.",
    "chat.start_new": "Iniciar Novo Chat",
    "chat.send": "Enviar",
    "chat.stop": "Parar",
    "toolbar.label": "Ferramentas do chat",
    "toolbar.compare": "Comparar item",
    "toolbar.compare_tip_build": "Comparar um item com seu equipamento no PoB2",
    "toolbar.compare_tip_nobuild": "Mostrar os atributos exatos de um item",
    "toolbar.price": "Preço",
    "toolbar.price_tip": "Perguntar quanto vale um item",
    "toolbar.price_prefill": "Quanto isso vale agora? ",
    "toolbar.trade": "Busca no Trade",
    "toolbar.trade_tip": "Obter um link pronto do site de Trade",
    "toolbar.trade_prefill": "Encontre um link de Trade para: ",
    "toolbar.passive_path": "Caminho passivo",
    "toolbar.passive_path_tip": "Menor caminho até um nó passivo",
    "toolbar.passive_path_prefill": "Qual é o caminho mais curto na árvore passiva para: ",
    "toolbar.undo_equipped": "Desfazer equipados ({count})",
    "toolbar.undo_tip": "Descartar os itens marcados como equipados aqui",
    "tree.loading": "Carregando Árvore Passiva do PoE 2 (v1.0)...",
    "tree.zoom_in": "Aumentar zoom",
    "tree.zoom_out": "Diminuir zoom",
    "tree.center": "Centralizar na build",
    "tree.legend_build": "Build: {count} nós — clique em qualquer nó para perguntar",
    "tree.legend_empty": "Dê zoom, arraste e clique em qualquer nó para perguntar",
    "tree.click_attach": "Clique para anexar ao chat",
    "tree.suggested_add": "Adicionar sugerido",
    "tree.suggested_add_pts": "Adicionar sugerido (+{pts} {unit})",
    "tree.suggested_remove": "Remover sugerido",
    "tree.allocated": "Alocado",
    "tree.pt_one": "pt",
    "tree.pt_many": "pts",
    "tree.nodes_count": "({count} nós)",
    "tree.close_highlight": "Fechar destaque (Esc)",
    "tree.not_allocated": "Não alocado",
    "tree.link_pin": "Passe o mouse para destacar • Clique para fixar",
    "tree.link_unpin": "Clique de novo para desafixar",
    "tree.link_show": "Clique para ver na árvore passiva",
    "settings.title": "Configurações",
    "settings.subtitle": "Salvo neste computador para o app web, CLI e servidor MCP",
    "settings.loading": "Carregando configurações...",
    "settings.language_title": "Idioma da Interface",
    "settings.language_desc":
      "Altera menus, botões e dicas no workspace e overlay. Nomes oficiais de itens e passivas do PoE 2 permanecem inalterados.",
    "settings.ai_cli_title": "CLI de IA",
    "settings.ai_cli_main": "CLI principal",
    "settings.ai_cli_fallback": "CLI reserva",
    "settings.ai_cli_none": "Nenhum",
    "settings.price_title": "Consulta de preço ao vivo",
    "settings.window_title": "Janela de inicialização",
    "settings.window_label": "Abrir em janela de aplicativo dedicada",
    "settings.window_desc":
      "Abre o Path of Assistant em sua própria janela Chrome/Edge sem abas.",
    "settings.updates_title": "Atualizações",
    "settings.check_updates": "Verificar atualizações",
    "settings.close": "Fechar",
  },
  ru: {
    "nav.environments": "Профили",
    "nav.new_chat": "Новый чат",
    "nav.equipment": "Снаряжение",
    "nav.skills": "Умения",
    "nav.passive_tree": "Древо пассивок",
    "nav.hide": "Скрыть",
    "nav.settings": "Настройки",
    "nav.overlay": "Оверлей",
    "nav.sync_pob": "Синхр. PoB2",
    "nav.import_build": "Импорт",
    "nav.build_memory": "Память билда",
    "nav.paste_item": "Вставить предмет",
    "empty.title": "Импортируйте билд PoB2 или Mobalytics",
    "empty.open_tree": "Открыть древо пассивок PoE 2",
    "chat.placeholder": "Задайте вопрос, перетащите предмет/узел или вставьте код PoB2...",
    "chat.analyzing": "Анализ...",
    "chat.error_title": "В этом чате произошла ошибка",
    "chat.error_body":
      "Длинные диалоги могут достигать лимита контекста. Начните новый чат — ваш билд и память сохранятся.",
    "chat.start_new": "Начать новый чат",
    "chat.send": "Отправить",
    "chat.stop": "Стоп",
    "toolbar.label": "Инструменты чата",
    "toolbar.compare": "Сравнить предмет",
    "toolbar.compare_tip_build": "Сравнить предмет с текущей экипировкой в PoB2",
    "toolbar.compare_tip_nobuild": "Показать точные характеристики предмета",
    "toolbar.price": "Цена",
    "toolbar.price_tip": "Узнать стоимость предмета",
    "toolbar.price_prefill": "Сколько это сейчас стоит? ",
    "toolbar.trade": "Поиск на Trade",
    "toolbar.trade_tip": "Получить готовую ссылку для Trade",
    "toolbar.trade_prefill": "Найди ссылку на Trade для: ",
    "toolbar.passive_path": "Путь по древу",
    "toolbar.passive_path_tip": "Кратчайший путь до пассивного узла",
    "toolbar.passive_path_prefill": "Какой кратчайший путь по древу пассивок до: ",
    "toolbar.undo_equipped": "Отменить надетое ({count})",
    "toolbar.undo_tip": "Сбросить предметы, отмеченные здесь как надетые",
    "tree.loading": "Загрузка древа пассивок PoE 2 (v1.0)...",
    "tree.zoom_in": "Приблизить",
    "tree.zoom_out": "Отдалить",
    "tree.center": "Центрировать на билде",
    "tree.legend_build": "Билд: {count} узлов — нажмите на узел, чтобы спросить",
    "tree.legend_empty": "Приближайте, перемещайте и нажимайте на узлы",
    "tree.click_attach": "Нажмите, чтобы прикрепить к чату",
    "tree.suggested_add": "Рекомендуется добавить",
    "tree.suggested_add_pts": "Добавить (+{pts} {unit})",
    "tree.suggested_remove": "Рекомендуется убрать",
    "tree.allocated": "Выбрано",
    "tree.pt_one": "очко",
    "tree.pt_many": "очк.",
    "tree.nodes_count": "({count} узл.)",
    "tree.close_highlight": "Снять подсветку (Esc)",
    "tree.not_allocated": "Не взято",
    "tree.link_pin": "Наведите, чтобы подсветить • Нажмите, чтобы закрепить",
    "tree.link_unpin": "Нажмите ещё раз, чтобы открепить",
    "tree.link_show": "Нажмите, чтобы показать на дереве пассивных умений",
    "settings.title": "Настройки",
    "settings.subtitle": "Сохраняется локально для веб-приложения, CLI и MCP-сервера",
    "settings.loading": "Загрузка настроек...",
    "settings.language_title": "Язык интерфейса",
    "settings.language_desc":
      "Меняет меню, кнопки и подсказки в приложении и оверлее. Официальные названия PoE 2 не меняются.",
    "settings.ai_cli_title": "ИИ CLI",
    "settings.ai_cli_main": "Основной CLI",
    "settings.ai_cli_fallback": "Резервный CLI",
    "settings.ai_cli_none": "Нет",
    "settings.price_title": "Проверка цен Trade в реальном времени",
    "settings.window_title": "Окно запуска",
    "settings.window_label": "Открывать в отдельном окне приложения",
    "settings.window_desc":
      "Открывает Path of Assistant в отдельном окне Chrome/Edge без вкладок браузера.",
    "settings.updates_title": "Обновления",
    "settings.check_updates": "Проверить обновления",
    "settings.close": "Закрыть",
  },
  ja: {
    "nav.environments": "環境",
    "nav.new_chat": "新規チャット",
    "nav.equipment": "装備",
    "nav.skills": "スキル",
    "nav.passive_tree": "パッシブツリー",
    "nav.hide": "隠す",
    "nav.settings": "設定",
    "nav.overlay": "オーバーレイ",
    "nav.sync_pob": "PoB2同期",
    "nav.import_build": "インポート",
    "nav.build_memory": "ビルドメモリ",
    "nav.paste_item": "アイテム貼付",
    "empty.title": "PoB2またはMobalyticsビルドをインポート",
    "empty.open_tree": "PoE 2 パッシブツリーを開く",
    "chat.placeholder": "質問を入力、アイテム/ノードをドラッグ、またはPoB2コードを貼り付け...",
    "chat.analyzing": "分析中...",
    "chat.error_title": "チャットで問題が発生しました",
    "chat.error_body":
      "長い会話はコンテキスト上限に達する場合があります。新しいチャットを開始してください（ビルドとメモリは保持されます）。",
    "chat.start_new": "新しいチャットを開始",
    "chat.send": "送信",
    "chat.stop": "停止",
    "toolbar.label": "チャットツール",
    "toolbar.compare": "アイテム比較",
    "toolbar.compare_tip_build": "PoB2で装備中のアイテムと比較",
    "toolbar.compare_tip_nobuild": "アイテムの正確なステータスを表示",
    "toolbar.price": "価格チェック",
    "toolbar.price_tip": "アイテムの相場を質問",
    "toolbar.price_prefill": "このアイテムの現在の相場は？ ",
    "toolbar.trade": "トレード検索",
    "toolbar.trade_tip": "トレードサイトの検索リンクを作成",
    "toolbar.trade_prefill": "次のトレード検索リンクを作って: ",
    "toolbar.passive_path": "パッシブ経路",
    "toolbar.passive_path_tip": "パッシブノードまでの最短経路",
    "toolbar.passive_path_prefill": "次のパッシブノードまでの最短経路は: ",
    "toolbar.undo_equipped": "装備変更を戻す ({count})",
    "toolbar.undo_tip": "ここで装備済みにしたアイテムを取り消す",
    "tree.loading": "PoE 2 パッシブツリー (v1.0) を読み込み中...",
    "tree.zoom_in": "拡大",
    "tree.zoom_out": "縮小",
    "tree.center": "ビルド経路を中央に表示",
    "tree.legend_build": "ビルド経路: {count} ノード — ノードをクリックして質問",
    "tree.legend_empty": "拡大・移動してパッシブノードをクリックして質問",
    "tree.click_attach": "クリックしてチャットに添付",
    "tree.suggested_add": "追加候補",
    "tree.suggested_add_pts": "追加候補 (+{pts} {unit})",
    "tree.suggested_remove": "削除候補",
    "tree.allocated": "取得済み",
    "tree.pt_one": "pt",
    "tree.pt_many": "pts",
    "tree.nodes_count": "({count} ノード)",
    "tree.close_highlight": "ハイライトを閉じる (Esc)",
    "tree.not_allocated": "未割り当て",
    "tree.link_pin": "ホバーで強調表示 • クリックで固定",
    "tree.link_unpin": "もう一度クリックで固定解除",
    "tree.link_show": "クリックでパッシブツリーに表示",
    "settings.title": "設定",
    "settings.subtitle": "Webアプリ、CLI、MCPサーバー用にこのPCへ保存されます",
    "settings.loading": "設定を読み込み中...",
    "settings.language_title": "インターフェース言語",
    "settings.language_desc":
      "ワークスペースとオーバーレイのメニュー・ボタン・ツールチップを切り替えます。PoE 2公式のアイテム・パッシブ名は変更されません。",
    "settings.ai_cli_title": "AI CLI",
    "settings.ai_cli_main": "メインCLI",
    "settings.ai_cli_fallback": "フォールバックCLI",
    "settings.ai_cli_none": "なし",
    "settings.price_title": "ライブトレード価格チェック",
    "settings.window_title": "起動ウィンドウ",
    "settings.window_label": "独立したアプリウィンドウで開く",
    "settings.window_desc":
      "ブラウザのタブなしでChrome/Edgeの専用ウィンドウで開きます。",
    "settings.updates_title": "アップデート",
    "settings.check_updates": "アップデートを確認",
    "settings.close": "閉じる",
  },
  "zh-TW": {
    "nav.environments": "環境",
    "nav.new_chat": "新對話",
    "nav.equipment": "裝備",
    "nav.skills": "技能",
    "nav.passive_tree": "天賦樹",
    "nav.hide": "隱藏",
    "nav.settings": "設定",
    "nav.overlay": "覆蓋層",
    "nav.sync_pob": "同步 PoB2",
    "nav.import_build": "匯入",
    "nav.build_memory": "流派記憶",
    "nav.paste_item": "貼上物品",
    "empty.title": "匯入 PoB2 或 Mobalytics 流派",
    "empty.open_tree": "開啟 PoE 2 天賦樹",
    "chat.placeholder": "輸入問題、拖曳物品/節點，或貼上 PoB2 代碼...",
    "chat.analyzing": "分析中...",
    "chat.error_title": "此對話發生問題",
    "chat.error_body":
      "過長的對話可能會達到上下文上限。請在此環境開啟新對話，你的流派與記憶將會保留。",
    "chat.start_new": "開始新對話",
    "chat.send": "送出",
    "chat.stop": "停止",
    "toolbar.label": "對話工具",
    "toolbar.compare": "比較物品",
    "toolbar.compare_tip_build": "在 PoB2 中與已裝備的物品比較",
    "toolbar.compare_tip_nobuild": "顯示物品的精確數值",
    "toolbar.price": "查價",
    "toolbar.price_tip": "詢問物品目前價值",
    "toolbar.price_prefill": "這件物品現在值多少？ ",
    "toolbar.trade": "市集搜尋",
    "toolbar.trade_tip": "產生市集搜尋連結",
    "toolbar.trade_prefill": "幫我產生市集搜尋連結：",
    "toolbar.passive_path": "天賦路徑",
    "toolbar.passive_path_tip": "前往指定天賦節點的最短路徑",
    "toolbar.passive_path_prefill": "前往這個天賦節點的最短路徑是：",
    "toolbar.undo_equipped": "復原已裝備 ({count})",
    "toolbar.undo_tip": "取消在此標記為已裝備的物品",
    "tree.loading": "正在載入 PoE 2 天賦樹 (v1.0)...",
    "tree.zoom_in": "放大",
    "tree.zoom_out": "縮小",
    "tree.center": "置中於流派路徑",
    "tree.legend_build": "流派路徑：{count} 個節點 — 點擊任一節點提問",
    "tree.legend_empty": "縮放、拖曳並點擊任一天賦節點提問",
    "tree.click_attach": "點擊附加到對話",
    "tree.suggested_add": "建議點選",
    "tree.suggested_add_pts": "建議點選 (+{pts} {unit})",
    "tree.suggested_remove": "建議移除",
    "tree.allocated": "已配置",
    "tree.pt_one": "點",
    "tree.pt_many": "點",
    "tree.nodes_count": "({count} 個節點)",
    "tree.close_highlight": "關閉標記 (Esc)",
    "tree.not_allocated": "未配置",
    "tree.link_pin": "滑鼠移過可標示 • 點擊可固定",
    "tree.link_unpin": "再次點擊可取消固定",
    "tree.link_show": "點擊可在天賦樹上顯示",
    "settings.title": "設定",
    "settings.subtitle": "儲存在本機，供網頁版、CLI 與 MCP 伺服器共用",
    "settings.loading": "載入設定中...",
    "settings.language_title": "介面語言",
    "settings.language_desc":
      "切換工作區與覆蓋層的選單、按鈕與提示文字。PoE 2 官方物品、技能與天賦名稱保持不變。",
    "settings.ai_cli_title": "AI CLI",
    "settings.ai_cli_main": "主要 CLI",
    "settings.ai_cli_fallback": "備援 CLI",
    "settings.ai_cli_none": "無",
    "settings.price_title": "即時市集查價",
    "settings.window_title": "啟動視窗",
    "settings.window_label": "以獨立應用程式視窗開啟",
    "settings.window_desc":
      "在無瀏覽器分頁的獨立 Chrome/Edge 視窗中開啟 Path of Assistant。",
    "settings.updates_title": "更新",
    "settings.check_updates": "檢查更新",
    "settings.close": "關閉",
  },
};

interface I18nContextValue {
  lang: UiLanguage;
  setLang: (next: UiLanguage) => Promise<void>;
  t: (key: TranslationKey, vars?: Record<string, string | number>) => string;
}

const I18nContext = createContext<I18nContextValue>({
  lang: "en",
  setLang: async () => {},
  t: (key) => EN[key],
});

function readStoredLanguage(): UiLanguage {
  if (typeof window === "undefined") return "en";
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw && VALID_LANGS.has(raw)) return raw as UiLanguage;
  } catch {
    // ignore storage errors
  }
  return "en";
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<UiLanguage>("en");

  useEffect(() => {
    const stored = readStoredLanguage();
    if (stored !== "en") setLangState(stored);

    let cancelled = false;
    getAppSettings()
      .then((s) => {
        if (cancelled) return;
        const serverLang = s.ui_language;
        if (serverLang && VALID_LANGS.has(serverLang)) {
          setLangState(serverLang);
          try {
            window.localStorage.setItem(STORAGE_KEY, serverLang);
          } catch {
            // ignore
          }
        }
      })
      .catch(() => {
        // Non-fatal: keep localStorage/default language
      });

    const onStorage = (e: StorageEvent) => {
      if (e.key === STORAGE_KEY && e.newValue && VALID_LANGS.has(e.newValue)) {
        setLangState(e.newValue as UiLanguage);
      }
    };
    window.addEventListener("storage", onStorage);
    return () => {
      cancelled = true;
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.lang = lang;
    }
  }, [lang]);

  const setLang = useCallback(async (next: UiLanguage) => {
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore
    }
    await setUiLanguage(next);
  }, []);

  const t = useCallback(
    (key: TranslationKey, vars?: Record<string, string | number>): string => {
      const template = TRANSLATIONS[lang]?.[key] ?? EN[key] ?? key;
      if (!vars) return template;
      return template.replace(/\{(\w+)\}/g, (_, name: string) =>
        vars[name] !== undefined ? String(vars[name]) : `{${name}}`
      );
    },
    [lang]
  );

  const value = useMemo(() => ({ lang, setLang, t }), [lang, setLang, t]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  return useContext(I18nContext);
}

const nameCacheByLang = new Map<string, Map<string, string>>();
const statCacheByLang = new Map<string, Map<string, string>>();

function getLangCache(store: Map<string, Map<string, string>>, lang: string): Map<string, string> {
  let map = store.get(lang);
  if (!map) {
    map = new Map<string, string>();
    store.set(lang, map);
  }
  return map;
}

/**
 * Localizes English PoE 2 item/skill names and stat lines using the official in-game
 * translation tables served by `/api/i18n/localize`, with in-memory caching per language.
 */
export function useLocalizedGameTexts(names: string[], stats: string[]) {
  const { lang } = useI18n();
  const [, setVersion] = useState(0);

  const namesKey = names.join("\u0001");
  const statsKey = stats.join("\u0001");

  useEffect(() => {
    if (lang === "en") return;
    const nameCache = getLangCache(nameCacheByLang, lang);
    const statCache = getLangCache(statCacheByLang, lang);

    const missingNames = Array.from(new Set(names.filter((n) => n && !nameCache.has(n))));
    const missingStats = Array.from(new Set(stats.filter((s) => s && !statCache.has(s))));
    if (missingNames.length === 0 && missingStats.length === 0) return;

    let cancelled = false;
    localizeGameText(lang, missingNames, missingStats)
      .then((res) => {
        if (cancelled) return;
        for (const n of missingNames) {
          nameCache.set(n, res.names[n] ?? n);
        }
        for (const s of missingStats) {
          statCache.set(s, res.stats[s] ?? s);
        }
        setVersion((v) => v + 1);
      })
      .catch(() => {
        // Non-fatal: keep English fallback
      });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lang, namesKey, statsKey]);

  const locName = useCallback(
    (name: string) => {
      if (!name || lang === "en") return name;
      return nameCacheByLang.get(lang)?.get(name) ?? name;
    },
    [lang]
  );

  const locStat = useCallback(
    (stat: string) => {
      if (!stat || lang === "en") return stat;
      return statCacheByLang.get(lang)?.get(stat) ?? stat;
    },
    [lang]
  );

  return { locName, locStat };
}
