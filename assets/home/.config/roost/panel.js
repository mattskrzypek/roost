// Apply the desktop appearance using the target machine's current display geometry.
const desktops = desktopsForActivity(currentActivity());
const wallpaper = "file://@URI_HOME@/@WALLPAPER_DIR@";
const desktopProfile = "@PROFILE@" === "pc";
for (const desktop of desktops) {
    if (desktop.screen < 0) continue;
    const geometry = screenGeometry(desktop.screen);
    const portrait = geometry.height > geometry.width;
    desktop.wallpaperPlugin = "org.kde.image";
    desktop.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    desktop.writeConfig("Image", wallpaper + (portrait ? "wallpaper-portrait.png" : "wallpaper.png"));
    desktop.reloadConfig();
    if (desktopProfile && portrait && !desktop.widgets("org.kde.plasma.digitalclock").length) {
        desktop.addWidget("org.kde.plasma.digitalclock", 64, 48, 176, 80);
    }
}

const existing = panels();
const panel = existing.find(candidate => candidate.screen === 0) || new Panel();
panel.location = "top";
panel.height = 28;
panel.floating = true;
panel.lengthMode = "fill";
panel.hiding = "none";
for (const widget of panel.widgets()) widget.remove();
const launcher = panel.addWidget("org.kde.plasma.kicker");
launcher.currentConfigGroup = ["General"];
launcher.writeConfig("icon", "@LAUNCHER_ICON@");
panel.addWidget("org.kde.plasma.pager");
const tasks = panel.addWidget("org.kde.plasma.icontasks");
tasks.currentConfigGroup = ["General"];
tasks.writeConfig("launchers", "@PINS@");
@EXTRA_PANEL_WIDGETS@panel.addWidget("org.kde.plasma.marginsseparator");
panel.addWidget("org.kde.plasma.systemtray");
panel.addWidget("org.kde.plasma.digitalclock");
panel.addWidget("org.kde.plasma.showdesktop");
print("@THEME_NAME@ desktop ready.");
