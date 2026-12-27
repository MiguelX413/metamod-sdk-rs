// Test-only native appearance control. Requires info_target and the named
// Ricochet model assets; run only on isolated servers without clients.
#include <cstdio>
#include <extdll.h>
#include <meta_api.h>

static enginefuncs_t engine;
static globalvars_t *globals;
static meta_globals_t *meta;
static edict_t *source;
static int source_index, source_serial, models[2];
static char first_model[] = "models/disc.mdl";
static char second_model[] = "models/disc_hard.mdl";
static plugin_info_t info = {
    META_INTERFACE_VERSION, "SDK appearance fixture", "1", "",
    "metamod-sdk-rs", "", "APPNATIVE", PT_STARTUP, PT_NEVER
};

static void fail(const char *reason) {
    char message[192];
    std::snprintf(message, sizeof(message), "APPEARANCE FAIL native %s\n", reason);
    engine.pfnServerPrint(message);
}
static void check(const char *phase, int model) {
    char command[128];
    std::snprintf(command, sizeof(command), "sdk_appearance_check %d %d %s\n",
                  source_index, model, phase);
    engine.pfnServerCommand(command);
}
static void appearance(int phase) {
    engine.pfnSetModel(source, phase == 2 ? second_model : first_model);
    source->v.nextthink = -1;
    source->v.skin = phase; source->v.body = phase + 1; source->v.effects = 128;
    source->v.sequence = phase + 2; source->v.gaitsequence = phase + 3;
    source->v.frame = phase + 0.5f; source->v.animtime = phase + 0.25f;
    source->v.framerate = phase + 0.75f;
    for (int i = 0; i < 4; ++i) source->v.controller[i] = phase + i;
    source->v.blending[0] = phase + 4; source->v.blending[1] = phase + 5;
    source->v.scale = phase + 0.5f;
    source->v.rendermode = 1; source->v.renderamt = phase + 10.5f;
    source->v.rendercolor[0] = phase; source->v.rendercolor[1] = phase + 1;
    source->v.rendercolor[2] = phase + 2;
    source->v.renderfx = 0; source->v.colormap = phase + 100;
}
static bool capacity() {
    return globals->maxEntities - engine.pfnNumberOfEntities() >= 128;
}
static void prepare() {
    if (source || !capacity() || models[0] <= 0 || models[1] <= 0 || models[0] == models[1]) {
        fail("prepare preconditions"); return;
    }
    source = engine.pfnCreateNamedEntity(engine.pfnAllocString("info_target"));
    if (!source) { fail("allocation"); return; }
    source_index = engine.pfnIndexOfEdict(source);
    source_serial = source->serialnumber;
    appearance(1);
    check("live", models[0]);
}
static void change() {
    if (!source) { fail("missing source"); return; }
    appearance(2);
    check("changed", models[1]);
}
static void retire() {
    if (!source) { fail("missing source"); return; }
    engine.pfnRemoveEntity(source);
    source = nullptr;
    check("retired", 0);
}
static void reuse() {
    if (source || !capacity()) { fail("reuse preconditions"); return; }
    edict_t *held[64]{};
    int count = 0;
    for (; count < 64; ++count) {
        edict_t *candidate = engine.pfnCreateNamedEntity(engine.pfnAllocString("info_target"));
        if (!candidate) break;
        candidate->v.nextthink = -1;
        if (engine.pfnIndexOfEdict(candidate) == source_index) { source = candidate; break; }
        held[count] = candidate;
    }
    for (int i = 0; i < count; ++i) engine.pfnRemoveEntity(held[i]);
    if (!source || source->serialnumber == source_serial) {
        fail("original slot not reused with a new serial"); return;
    }
    char message[160];
    std::snprintf(message, sizeof(message),
                  "APPEARANCE NATIVE reuse slot=%d serial_before=%d serial_after=%d\n",
                  source_index, source_serial, source->serialnumber);
    engine.pfnServerPrint(message);
    appearance(3);
    check("reused", models[0]);
}
static int spawn(edict_t *edict) {
    if (engine.pfnIndexOfEdict(edict) == 0) {
        models[0] = engine.pfnPrecacheModel(first_model);
        models[1] = engine.pfnPrecacheModel(second_model);
    }
    meta->mres = MRES_IGNORED;
    return 0;
}
static void deactivate() {
    // Map teardown owns the remaining entity; never use its old pointer again.
    source = nullptr;
    models[0] = models[1] = 0;
    meta->mres = MRES_IGNORED;
}
static int hooks(DLL_FUNCTIONS *out, int *version) {
    if (*version != INTERFACE_VERSION) { *version = INTERFACE_VERSION; return 0; }
    *out = {};
    out->pfnSpawn = spawn;
    out->pfnServerDeactivate = deactivate;
    return 1;
}
extern "C" void GiveFnptrsToDll(enginefuncs_t *functions, globalvars_t *vars) {
    engine = *functions; globals = vars;
}
C_DLLEXPORT int Meta_Query(const char *, plugin_info_t **out, mutil_funcs_t *) { *out = &info; return 1; }
C_DLLEXPORT int Meta_Attach(PLUG_LOADTIME now, META_FUNCTIONS *out, meta_globals_t *vars, gamedll_funcs_t *) {
    if (now != PT_STARTUP) return 0;
    meta = vars;
    *out = {};
    out->pfnGetEntityAPI2 = hooks;
    engine.pfnAddServerCommand("sdk_appearance_prepare", prepare);
    engine.pfnAddServerCommand("sdk_appearance_change", change);
    engine.pfnAddServerCommand("sdk_appearance_retire", retire);
    engine.pfnAddServerCommand("sdk_appearance_reuse", reuse);
    return 1;
}
C_DLLEXPORT int Meta_Detach(PLUG_LOADTIME, PL_UNLOAD_REASON) { return 0; }
