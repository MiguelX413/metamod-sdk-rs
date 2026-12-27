// Disposable GameDLL for native RunPlayerMove contract observations. It uses
// deterministic synthetic movement, not a real game's physics or private data.
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <extdll.h>
#include <pm_defs.h>

static enginefuncs_t engine;
static const char *mode;
static int depth, visits;
static bool nested, replaced, queued, retired_return;
static edict_t *clients[2];

template<class T> struct Stub;
template<class R, class... A> struct Stub<R (*)(A...)> {
    static R call(A...) { return R(); }
};
static void flush() { std::fflush(stdout); }
static bool is(const char *value) { return mode && std::strcmp(mode, value) == 0; }
static void event(const char *name, int slot) {
    std::printf("MOVE_EVENT {\"event\":\"%s\",\"slot\":%d}\n", name, slot);
    flush();
}
static void keyvalue(edict_t *entity, KeyValueData *data) {
    if (std::strcmp(data->szKeyName, "classname") == 0)
        entity->v.classname = engine.pfnAllocString(data->szValue);
    data->fHandled = 1;
}
static qboolean connect(edict_t *, const char *, const char *, char[128]) { return 1; }
static void put(edict_t *entity) {
    const int slot = engine.pfnIndexOfEdict(entity);
    if (slot >= 1 && slot <= 2) clients[slot - 1] = entity;
    if (!entity->pvPrivateData) engine.pfnPvAllocEntPrivateData(entity, sizeof(int));
    entity->v.flags = FL_CLIENT | FL_FAKECLIENT;
    entity->v.movetype = MOVETYPE_WALK;
    entity->v.solid = SOLID_SLIDEBOX;
    entity->v.health = 100;
    entity->v.maxspeed = 250;
    entity->v.gravity = entity->v.friction = 1;
    entity->v.nextthink = -1;
    entity->v.origin.x = entity->v.origin.y = 0; entity->v.origin.z = 64;
    entity->v.mins.x = entity->v.mins.y = -16; entity->v.mins.z = -36;
    entity->v.maxs.x = entity->v.maxs.y = 16; entity->v.maxs.z = 36;
}
static void disconnect(edict_t *entity) {
    // The tolerant fixture has no C++ player object to dereference.
    if (!retired_return) event("disconnect", engine.pfnIndexOfEdict(entity));
    for (auto &client : clients) if (client == entity) client = nullptr;
}
static void nested_move(const char *phase) {
    if (nested || !clients[1]) return;
    nested = true;
    std::printf("MOVE_EVENT {\"event\":\"nested_begin\",\"phase\":\"%s\"}\n", phase);
    flush();
    const float angles[3] = {3, 4, 5};
    engine.pfnRunPlayerMove(clients[1], angles, 17, 19, 23, 2, 3, 10);
    std::printf("MOVE_EVENT {\"event\":\"nested_return\",\"phase\":\"%s\"}\n", phase);
    flush();
}
static void cmd_start(const edict_t *entity, const usercmd_t *cmd, unsigned int) {
    if (retired_return) { event("callback_after_retirement", 0); return; }
    ++depth;
    const int slot = engine.pfnIndexOfEdict(entity);
    // Read only this callback's live command. Do not retain its pointer.
    std::printf("MOVE_EVENT {\"event\":\"cmd_start\",\"slot\":%d,\"msec\":%u,"
        "\"angles\":[%.9g,%.9g,%.9g],\"forward\":%.9g,\"side\":%.9g,\"up\":%.9g,"
        "\"buttons\":%u,\"impulse\":%u,\"zero_fields\":%d}\n",
        slot, unsigned(cmd->msec), cmd->viewangles[0], cmd->viewangles[1], cmd->viewangles[2],
        cmd->forwardmove, cmd->sidemove, cmd->upmove, unsigned(cmd->buttons), unsigned(cmd->impulse),
        cmd->lerp_msec == 0 && cmd->lightlevel == 0 && cmd->weaponselect == 0
        && cmd->impact_index == 0 && cmd->impact_position[0] == 0
        && cmd->impact_position[1] == 0 && cmd->impact_position[2] == 0);
    flush();
    // Reenter the caller through a registered engine command. That command
    // overwrites the original angle buffer after the engine copied it.
    engine.pfnServerCommand("sdk_move_mark\n");
    engine.pfnServerExecute();
    if (depth != 1) return;
    if (is("nested-pre")) nested_move("cmd_start");
    if (is("replace") && !replaced) {
        replaced = true;
        if (slot < 1 || slot > 2 || clients[slot - 1] != entity) { event("failure", 0); return; }
        const int old_user = engine.pfnGetPlayerUserId(clients[slot - 1]);
        char command[64];
        std::snprintf(command, sizeof(command), "kick #%d\n", old_user);
        engine.pfnServerCommand(command);
        engine.pfnServerExecute();
        edict_t *replacement = engine.pfnCreateFakeClient("MoveReplacement");
        if (!replacement) { event("failure", 0); return; }
        put(replacement);
        std::printf("MOVE_EVENT {\"event\":\"replacement\",\"slot\":%d,\"old_user\":%d,\"new_user\":%d}\n",
                    engine.pfnIndexOfEdict(replacement), old_user, engine.pfnGetPlayerUserId(replacement));
        flush();
    }
    if ((is("queued-map") || is("sync-map")) && !queued) {
        queued = true;
        event("map_request", is("sync-map") ? 1 : 0);
        engine.pfnServerCommand("changelevel rc_deathmatch\n");
        if (is("sync-map")) {
            retired_return = true;
            engine.pfnServerExecute();
            // The old entity may be retired: do not read it after execution.
            event("map_execute_returned", visits);
        }
    }
}
static void prethink(edict_t *entity) {
    if (!retired_return) event("prethink", engine.pfnIndexOfEdict(entity));
}
static void pm_move(playermove_t *move, qboolean) {
    if (retired_return) { event("callback_after_retirement", 0); return; }
    const int slot = move->player_index + 1;
    std::printf("MOVE_EVENT {\"event\":\"pm_move\",\"slot\":%d,"
                "\"angles\":[%.9g,%.9g,%.9g],\"command_angles\":[%.9g,%.9g,%.9g]}\n",
                slot, move->angles[0], move->angles[1], move->angles[2],
                move->cmd.viewangles[0], move->cmd.viewangles[1], move->cmd.viewangles[2]);
    flush();
    if (is("nested-pm") && depth == 1) {
        nested_move("pm_move");
        std::printf("MOVE_EVENT {\"event\":\"movement_arena\",\"outer_slot\":%d,\"slot_now\":%d}\n",
                    slot, move->player_index + 1);
        flush();
    }
    // Deliberately do not repair state overwritten by a nested movement call.
    // The result encodes the current arena owner so interference is observable.
    const int current = move->player_index + 1;
    move->origin[0] = float(100 + current);
    move->origin[1] = float(200 + current);
    move->origin[2] = float(300 + current);
    move->velocity[0] = move->cmd.forwardmove;
    move->velocity[1] = move->cmd.sidemove;
    move->velocity[2] = move->cmd.upmove;
    move->onground = -1;
}
static void postthink(edict_t *entity) {
    if (!retired_return) event("postthink", engine.pfnIndexOfEdict(entity));
}
static void cmd_end(const edict_t *entity) {
    if (retired_return) { event("callback_after_retirement", 0); return; }
    event("cmd_end", engine.pfnIndexOfEdict(entity));
    --depth;
}
static void activate(edict_t *, int, int) { ++visits; }
static void deactivate() { clients[0] = clients[1] = nullptr; }
extern "C" void GiveFnptrsToDll(enginefuncs_t *functions, globalvars_t *) {
    engine = *functions;
    mode = std::getenv("METAMOD_MOVE_PROBE");
}
extern "C" void worldspawn(entvars_t *) {}
extern "C" int GetEntityAPI2(DLL_FUNCTIONS *out, int *version) {
    if (*version != INTERFACE_VERSION) { *version = INTERFACE_VERSION; return 0; }
    *out = {};
#define DEFAULT(slot) out->slot = Stub<decltype(out->slot)>::call
    DEFAULT(pfnGameInit); DEFAULT(pfnSpawn); DEFAULT(pfnThink); DEFAULT(pfnTouch);
    DEFAULT(pfnBlocked); DEFAULT(pfnSetAbsBox); DEFAULT(pfnStartFrame); DEFAULT(pfnPM_Init);
    DEFAULT(pfnSetupVisibility); DEFAULT(pfnAddToFullPack); DEFAULT(pfnCreateBaseline);
    DEFAULT(pfnCreateInstancedBaselines); DEFAULT(pfnRegisterEncoders);
    DEFAULT(pfnUpdateClientData); DEFAULT(pfnGetWeaponData); DEFAULT(pfnGetHullBounds);
    DEFAULT(pfnAllowLagCompensation); DEFAULT(pfnClientUserInfoChanged);
#undef DEFAULT
    out->pfnKeyValue = keyvalue;
    out->pfnClientConnect = connect; out->pfnClientPutInServer = put;
    out->pfnClientDisconnect = disconnect;
    out->pfnCmdStart = cmd_start; out->pfnCmdEnd = cmd_end;
    out->pfnPlayerPreThink = prethink; out->pfnPlayerPostThink = postthink;
    out->pfnPM_Move = pm_move;
    out->pfnServerActivate = activate; out->pfnServerDeactivate = deactivate;
    out->pfnGetGameDescription = []() -> const char * { return "SDK movement contract fixture"; };
    return 1;
}
extern "C" int GetEntityAPI(DLL_FUNCTIONS *out, int version) { return GetEntityAPI2(out, &version); }
