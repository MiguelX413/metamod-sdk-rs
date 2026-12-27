// Test-only caller for RunPlayerMove on isolated servers without real clients.
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <extdll.h>
#include <meta_api.h>

static enginefuncs_t engine;
static meta_globals_t *meta;
static DLL_FUNCTIONS game;
static const char *mode;
static int visits;
static bool started, moving;
static edict_t *source;
static float angles[3] = {12, 34, 0};
static plugin_info_t info = {
    META_INTERFACE_VERSION, "SDK movement contract probe", "1", "",
    "metamod-sdk-rs", "", "MOVEPROBE", PT_STARTUP, PT_NEVER
};
static bool is(const char *value) { return std::strcmp(mode, value) == 0; }
static void event(const char *name, int value) {
    std::printf("MOVE_EVENT {\"event\":\"%s\",\"value\":%d}\n", name, value);
    std::fflush(stdout);
}
static void mark() {
    event("command_reentry", moving ? 1 : 0);
    angles[0] = 91; angles[1] = 92; angles[2] = 93;
}
static edict_t *create(const char *name) {
    edict_t *entity = engine.pfnCreateFakeClient(name);
    if (!entity) return nullptr;
    char reason[128]{};
    if (!game.pfnClientConnect(entity, name, "loopback", reason)) return nullptr;
    game.pfnClientPutInServer(entity);
    return entity;
}
static void frame() {
    meta->mres = MRES_IGNORED;
    if (started) return;
    started = true;
    engine.pfnServerCommand("version\nmeta version\nmeta list\nmeta game\n");
    engine.pfnServerExecute();
    source = create("MoveOuter");
    edict_t *peer = create("MoveInner");
    if (!source || !peer) { event("failure", 0); engine.pfnServerCommand("quit\n"); return; }
    const int slot = engine.pfnIndexOfEdict(source);
    const int user = engine.pfnGetPlayerUserId(source);
    const int before = visits;
    const byte msec = is("zero") ? 0 : is("split") ? 101 : is("maximum") ? 255 : 20;
    std::printf("MOVE_EVENT {\"event\":\"begin\",\"schema_version\":1,\"case\":\"%s\",\"slot\":%d,\"user\":%d,\"msec\":%u}\n",
                mode, slot, user, unsigned(msec));
    std::fflush(stdout);
    meta->mres = MRES_HANDLED;
    moving = true;
    engine.pfnRunPlayerMove(source, angles, 123, -45, 6, 9, 7, msec);
    moving = false;
    const bool restored = meta->mres == MRES_HANDLED;
    if (visits == before && source) {
        // No intervening map retirement; the host retains client-slot storage.
        // Resolve the current occupant before observing a possible replacement.
        edict_t *current = engine.pfnPEntityOfEntIndex(slot);
        if (!current) { event("failure", 1); }
        else {
            std::printf("MOVE_EVENT {\"event\":\"returned\",\"map_changed\":false,\"slot\":%d,"
                "\"user_before\":%d,\"user_now\":%d,\"origin\":[%.9g,%.9g,%.9g],"
                "\"velocity\":[%.9g,%.9g,%.9g],\"globals_restored\":%s}\n",
                slot, user, engine.pfnGetPlayerUserId(current), current->v.origin.x,
                current->v.origin.y, current->v.origin.z, current->v.velocity.x,
                current->v.velocity.y, current->v.velocity.z, restored ? "true" : "false");
        }
    } else {
        // Never touch the pre-call edict after an observed map transition.
        std::printf("MOVE_EVENT {\"event\":\"returned\",\"map_changed\":true,\"globals_restored\":%s}\n",
                    restored ? "true" : "false");
    }
    std::fflush(stdout);
    meta->mres = MRES_IGNORED;
    if (!is("queued-map")) engine.pfnServerCommand("quit\n");
}
static void activated(edict_t *, int, int) {
    ++visits;
    event("map_activate", visits);
    if (started && is("queued-map") && visits == 2) engine.pfnServerCommand("quit\n");
    meta->mres = MRES_IGNORED;
}
static void deactivate() {
    source = nullptr;
    event("map_deactivate", visits);
    meta->mres = MRES_IGNORED;
}
static int pre(DLL_FUNCTIONS *out, int *version) {
    if (*version != INTERFACE_VERSION) { *version = INTERFACE_VERSION; return 0; }
    *out = {}; out->pfnStartFrame = frame; out->pfnServerDeactivate = deactivate;
    return 1;
}
static int post(DLL_FUNCTIONS *out, int *version) {
    if (*version != INTERFACE_VERSION) { *version = INTERFACE_VERSION; return 0; }
    *out = {}; out->pfnServerActivate = activated;
    return 1;
}
extern "C" void GiveFnptrsToDll(enginefuncs_t *functions, globalvars_t *) { engine = *functions; }
C_DLLEXPORT int Meta_Query(const char *version, plugin_info_t **out, mutil_funcs_t *) {
    if (std::strcmp(version, META_INTERFACE_VERSION)) return 0;
    *out = &info; return 1;
}
C_DLLEXPORT int Meta_Attach(PLUG_LOADTIME now, META_FUNCTIONS *out, meta_globals_t *vars, gamedll_funcs_t *original) {
    mode = std::getenv("METAMOD_MOVE_PROBE");
    if (now != PT_STARTUP || !mode || !original || !original->dllapi_table) return 0;
    const char *allowed[] = {"basic", "zero", "split", "maximum", "nested-pre", "nested-pm", "replace", "queued-map", "sync-map"};
    bool known = false;
    for (const char *value : allowed) known |= is(value);
    if (!known) return 0;
    meta = vars; game = *original->dllapi_table;
    *out = {}; out->pfnGetEntityAPI2 = pre; out->pfnGetEntityAPI2_Post = post;
    engine.pfnAddServerCommand("sdk_move_mark", mark);
    return 1;
}
C_DLLEXPORT int Meta_Detach(PLUG_LOADTIME, PL_UNLOAD_REASON) { return 0; }
