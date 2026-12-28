/*
 * ZNERTIA Nautilus live CSS reloader.
 *
 * Loaded only into Nautilus (via its user-local launcher). Nautilus 48 reads
 * ~/.config/gtk-4.0/gtk.css once at startup; this shim keeps a provider at
 * priority 801 (above GTK's user provider) and reloads it whenever the file
 * contents change. Other GTK apps are intentionally untouched.
 *
 * Deliberately uses only libc + dlopen/dlsym so it can be compiled with the
 * base gcc/libc6-dev packages ZNERTIA already requires (no GLib dev headers).
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef void GtkCssProvider;
typedef void GdkDisplay;
typedef void GtkStyleProvider;

typedef GtkCssProvider *(*css_provider_new_fn)(void);
typedef void (*css_provider_load_path_fn)(GtkCssProvider *, const char *);
typedef void (*add_provider_for_display_fn)(GdkDisplay *, GtkStyleProvider *, unsigned int);
typedef GdkDisplay *(*gdk_display_get_default_fn)(void);
typedef unsigned int (*g_timeout_add_fn)(unsigned int, int (*)(void *), void *);

typedef struct {
    GtkCssProvider *provider;
    css_provider_load_path_fn load_from_path;
    char path[4096];
    unsigned long long hash;
    int have_hash;
} LiveCssState;

static LiveCssState state = {0};
static void *gtk_handle = NULL;

static void *gtk_sym(const char *name)
{
    void *sym = dlsym(RTLD_DEFAULT, name);
    if (sym != NULL)
        return sym;
    if (gtk_handle == NULL)
        gtk_handle = dlopen("libgtk-4.so.1", RTLD_LAZY | RTLD_LOCAL | RTLD_NOLOAD);
    if (gtk_handle != NULL)
        sym = dlsym(gtk_handle, name);
    return sym;
}

static int read_file_hash(const char *path, unsigned long long *out_hash)
{
    FILE *file = fopen(path, "rb");
    unsigned char buffer[4096];
    size_t count;
    unsigned long long hash = 1469598103934665603ULL;
    if (file == NULL)
        return 0;
    while ((count = fread(buffer, 1, sizeof(buffer), file)) > 0) {
        for (size_t i = 0; i < count; i++) {
            hash ^= buffer[i];
            hash *= 1099511628211ULL;
        }
    }
    fclose(file);
    *out_hash = hash;
    return 1;
}

static int is_nautilus(void)
{
    FILE *file = fopen("/proc/self/comm", "r");
    char comm[64] = {0};
    if (file == NULL)
        return 0;
    if (fgets(comm, sizeof(comm), file) == NULL) {
        fclose(file);
        return 0;
    }
    fclose(file);
    size_t length = strlen(comm);
    while (length > 0 && (comm[length - 1] == '\n' || comm[length - 1] == '\r'))
        comm[--length] = '\0';
    return strcmp(comm, "nautilus") == 0;
}

static int poll_css(void *user_data)
{
    (void)user_data;

    if (state.provider == NULL) {
        css_provider_new_fn provider_new =
            (css_provider_new_fn)gtk_sym("gtk_css_provider_new");
        state.load_from_path =
            (css_provider_load_path_fn)gtk_sym("gtk_css_provider_load_from_path");
        add_provider_for_display_fn add_provider =
            (add_provider_for_display_fn)gtk_sym("gtk_style_context_add_provider_for_display");
        gdk_display_get_default_fn get_display =
            (gdk_display_get_default_fn)gtk_sym("gdk_display_get_default");

        if (provider_new == NULL || state.load_from_path == NULL || add_provider == NULL ||
            get_display == NULL)
            return 1;

        GdkDisplay *display = get_display();
        if (display == NULL)
            return 1;

        state.provider = provider_new();
        if (state.provider == NULL)
            return 1;
        add_provider(display, (GtkStyleProvider *)state.provider, 801);
    }

    unsigned long long hash = 0;
    if (!read_file_hash(state.path, &hash))
        return 1;
    if (!state.have_hash || hash != state.hash) {
        state.hash = hash;
        state.have_hash = 1;
        state.load_from_path(state.provider, state.path);
    }
    return 1;
}

__attribute__((constructor)) static void nautilus_live_css_init(void)
{
    const char *config_home;
    g_timeout_add_fn timeout_add;
    if (!is_nautilus())
        return;

    config_home = getenv("XDG_CONFIG_HOME");
    if (config_home == NULL || config_home[0] == '\0') {
        const char *home = getenv("HOME");
        if (home == NULL || home[0] == '\0')
            return;
        if (snprintf(state.path, sizeof(state.path), "%s/.config/gtk-4.0/gtk.css", home) >=
            (int)sizeof(state.path))
            return;
    } else if (snprintf(state.path, sizeof(state.path), "%s/gtk-4.0/gtk.css", config_home) >=
               (int)sizeof(state.path)) {
        return;
    }

    timeout_add = (g_timeout_add_fn)dlsym(RTLD_DEFAULT, "g_timeout_add");
    if (timeout_add == NULL)
        return;
    timeout_add(150, poll_css, NULL);
}
