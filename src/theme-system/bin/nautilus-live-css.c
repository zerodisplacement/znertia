/*
 * ZNERTIA Nautilus live CSS reloader.
 *
 * Loaded only into Nautilus (via its user-local launcher). Nautilus 48 reads
 * ~/.config/gtk-4.0/gtk.css once at startup; this shim keeps a provider at
 * priority 801 (above GTK's user provider) and reloads it whenever the file
 * contents change. Other GTK apps are intentionally untouched.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <glib.h>
#include <stdio.h>
#include <string.h>

typedef struct _GtkCssProvider GtkCssProvider;
typedef struct _GdkDisplay GdkDisplay;
typedef struct _GtkStyleProvider GtkStyleProvider;

typedef GtkCssProvider *(*css_provider_new_fn)(void);
typedef void (*css_provider_load_path_fn)(GtkCssProvider *, const char *);
typedef void (*add_provider_for_display_fn)(GdkDisplay *, GtkStyleProvider *, guint);
typedef GdkDisplay *(*gdk_display_get_default_fn)(void);

typedef struct {
    GtkCssProvider *provider;
    css_provider_load_path_fn load_from_path;
    gchar *path;
    guint64 hash;
    gboolean have_hash;
} LiveCssState;

static LiveCssState state = {0};
static void *gtk_handle = NULL;

static gpointer gtk_sym(const char *name)
{
    gpointer sym = dlsym(RTLD_DEFAULT, name);
    if (sym != NULL)
        return sym;
    if (gtk_handle == NULL)
        gtk_handle = dlopen("libgtk-4.so.1", RTLD_LAZY | RTLD_LOCAL | RTLD_NOLOAD);
    if (gtk_handle != NULL)
        sym = dlsym(gtk_handle, name);
    return sym;
}

static guint64 hash_bytes(const gchar *data, gsize length)
{
    guint64 hash = 1469598103934665603ULL;
    for (gsize i = 0; i < length; i++) {
        hash ^= (guchar)data[i];
        hash *= 1099511628211ULL;
    }
    return hash;
}

static gboolean is_nautilus(void)
{
    FILE *file = fopen("/proc/self/comm", "r");
    char comm[64] = {0};
    if (file == NULL)
        return FALSE;
    if (fgets(comm, sizeof(comm), file) == NULL) {
        fclose(file);
        return FALSE;
    }
    fclose(file);
    g_strchomp(comm);
    return strcmp(comm, "nautilus") == 0;
}

static gboolean poll_css(gpointer user_data)
{
    (void)user_data;

    if (state.provider == NULL) {
        css_provider_new_fn provider_new = (css_provider_new_fn)gtk_sym("gtk_css_provider_new");
        state.load_from_path =
            (css_provider_load_path_fn)gtk_sym("gtk_css_provider_load_from_path");
        add_provider_for_display_fn add_provider =
            (add_provider_for_display_fn)gtk_sym("gtk_style_context_add_provider_for_display");
        gdk_display_get_default_fn get_display =
            (gdk_display_get_default_fn)gtk_sym("gdk_display_get_default");

        if (provider_new == NULL || state.load_from_path == NULL || add_provider == NULL ||
            get_display == NULL)
            return G_SOURCE_CONTINUE;

        GdkDisplay *display = get_display();
        if (display == NULL)
            return G_SOURCE_CONTINUE;

        state.provider = provider_new();
        if (state.provider == NULL)
            return G_SOURCE_CONTINUE;
        add_provider(display, (GtkStyleProvider *)state.provider, 801);
    }

    gchar *contents = NULL;
    gsize length = 0;
    if (!g_file_get_contents(state.path, &contents, &length, NULL))
        return G_SOURCE_CONTINUE;

    guint64 hash = hash_bytes(contents, length);
    g_free(contents);
    if (!state.have_hash || hash != state.hash) {
        state.hash = hash;
        state.have_hash = TRUE;
        state.load_from_path(state.provider, state.path);
    }
    return G_SOURCE_CONTINUE;
}

__attribute__((constructor)) static void nautilus_live_css_init(void)
{
    if (!is_nautilus())
        return;
    state.path = g_build_filename(g_get_user_config_dir(), "gtk-4.0", "gtk.css", NULL);
    g_timeout_add(150, poll_css, NULL);
}
