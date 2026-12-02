/* Drives real AudioEngine playback only in the isolated smoke-build game. */
static char smoke_directory[MAX_PATH];
static float smoke_argument1, smoke_argument3;
static ULONGLONG smoke_at, first_tick;
static int smoke_step, smoke_voice, smoke_loop, smoke_music;

static void smoke_path(const GameString *path, float arg1, float arg3) {
    if (smoke_at || path->size >= sizeof smoke_directory) return;
    const char *bytes = path->capacity < sizeof path->data.small ? path->data.small : path->data.heap;
    const char *name = bytes;
    for (size_t i = 0; i < path->size; ++i)
        if (bytes[i] == '/' || bytes[i] == '\\') name = bytes + i + 1;
    memcpy(smoke_directory, bytes, (size_t)(name - bytes));
    smoke_argument1 = arg1;
    smoke_argument3 = arg3;
    smoke_at = GetTickCount64() + 3500;
}

static int smoke_play(const char *asset, bool loop) {
    char full[MAX_PATH];
    snprintf(full, sizeof full, "%s%s", smoke_directory, asset);
    GameString path = {0};
    path.size = (unsigned)strlen(full);
    if (path.size < sizeof path.data.small) {
        path.capacity = sizeof path.data.small - 1;
        memcpy(path.data.small, full, path.size + 1);
    } else {
        path.capacity = path.size;
        path.data.heap = full;
    }
    float output = 0;
    return heal_play(&path, loop, .025f, smoke_argument1, &output, smoke_argument3, NULL);
}

static void smoke_tick(void) {
    ULONGLONG now = GetTickCount64();
    if (!first_tick) {
        first_tick = now;
        smoke_trace("first frame", 0);
    }
    if (!smoke_at || now < smoke_at) return;
    smoke_trace("stage", smoke_step);
    switch (smoke_step++) {
        case 0:
            smoke_play("se005.ogg", false);
            smoke_voice = smoke_play("voice001.ogg", false);
            smoke_loop = smoke_play("se012.ogg", true);
            smoke_at = now + 2400;
            break;
        case 1:
            smoke_play("se005.ogg", false);
            heal_stop(smoke_voice);
            smoke_voice = smoke_play("voice001.ogg", false);
            smoke_at = now + 2400;
            break;
        case 2:
            heal_stop(smoke_voice);
            heal_stop(smoke_loop);
            smoke_music = smoke_play("bgm002.ogg", true);
            smoke_at = now + 1200;
            break;
        case 3:
            heal_stop(smoke_music);
            smoke_music = smoke_play("bgm003.ogg", false);
            smoke_at = now + 1200;
            break;
        case 4:
            heal_stop(smoke_music);
            smoke_at = now + 800;
            break;
        default:
            ExitProcess(0);
    }
}
