#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winhttp.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "symbols.h"

/* MSVC x86 string ABI and AudioEngine signatures for this verified player. */
typedef struct {
    union { char small[16]; const char *heap; } data;
    unsigned size, capacity;
} GameString;

typedef int (__cdecl *PlayFn)(const GameString *, bool, float, float, float *, float, const void *);
typedef void (__cdecl *AudioIdFn)(int);
typedef void (__cdecl *AudioAllFn)(void);
typedef bool (__cdecl *SeekFn)(int, float);
typedef int (__cdecl *StateFn)(int);
typedef float (__cdecl *FloatFn)(int);
typedef bool (__cdecl *LoopFn)(int);
typedef void *(__cdecl *DirectorFn)(void);
typedef float (__thiscall *DeltaFn)(const void *);

static struct {
    PlayFn play;
    AudioIdFn stop, pause, resume;
    AudioAllFn pause_all, resume_all;
    SeekFn seek;
    StateFn state;
    FloatFn duration, position;
    LoopFn loop;
    DirectorFn director;
    DeltaFn delta;
} engine;

typedef struct {
    bool used, emitted, paused, reset_position, loop;
    int audio_id;
    unsigned serial, round;
    float position, duration;
    const char *kind;
    char name[256];
} Playback;

static INIT_ONCE initialized = INIT_ONCE_STATIC_INIT;
static Playback active[256];
static unsigned serial, event_id;
static DWORD owner;
static ULONGLONG poll_at;
static char root[MAX_PATH * 6], token[129], session[64];
static unsigned short port;
static HANDLE ready;
static SRWLOCK queue_lock = SRWLOCK_INIT;
static char queue[256][MAX_PATH * 6 + 1050];
static unsigned head, count;

#ifdef HEAL_SMOKE
static void smoke_trace(const char *step, int id) {
    FILE *log = fopen(".dglab-heal/smoke.log", "a");
    if (log) { fprintf(log, "%s %d\n", step, id); fclose(log); }
}
#endif

static bool json_escape(const char *source, char *dest, size_t limit) {
    while (*source) {
        unsigned char c = (unsigned char)*source++;
        if (c < 32) return false;
        if (limit <= 1 + (c == '\\' || c == '"')) return false;
        if (c == '\\' || c == '"') { *dest++ = '\\'; --limit; }
        *dest++ = (char)c;
        --limit;
    }
    *dest = 0;
    return true;
}

static DWORD WINAPI send_messages(void *unused) {
    (void)unused;
    HINTERNET http = WinHttpOpen(L"DGLAB-RPG HealAudio", WINHTTP_ACCESS_TYPE_NO_PROXY, NULL, NULL, 0);
    if (!http) return 1;
    WinHttpSetTimeouts(http, 250, 250, 250, 250);
    HINTERNET server = WinHttpConnect(http, L"127.0.0.1", port, 0);
    if (!server) { WinHttpCloseHandle(http); return 1; }
    for (;;) {
        WaitForSingleObject(ready, INFINITE);
        for (;;) {
            char body[sizeof queue[0]];
            AcquireSRWLockExclusive(&queue_lock);
            if (!count) { ReleaseSRWLockExclusive(&queue_lock); break; }
            strcpy(body, queue[head]);
            head = (head + 1) % ARRAYSIZE(queue);
            --count;
            ReleaseSRWLockExclusive(&queue_lock);
            HINTERNET request = WinHttpOpenRequest(server, L"POST", L"/event", NULL, NULL, NULL, 0);
            if (!request) continue;
            DWORD length = (DWORD)strlen(body);
            if (WinHttpSendRequest(request, L"Content-Type: application/json\r\n", (DWORD)-1,
                                   body, length, length, 0)) WinHttpReceiveResponse(request, NULL);
            WinHttpCloseHandle(request);
        }
    }
}

static void emit(const Playback *play, bool start, float seconds) {
    if (!ready) return;
    char escaped[2 * sizeof play->name];
    if (!json_escape(play->name, escaped, sizeof escaped)) return;
    unsigned ms = seconds > 0 && seconds <= 86400 ? (unsigned)ceilf(seconds * 1000) : 0;
    AcquireSRWLockExclusive(&queue_lock);
    if (count < ARRAYSIZE(queue)) {
        char *body = queue[(head + count) % ARRAYSIZE(queue)];
        int written = snprintf(body, sizeof queue[0],
            "{\"source\":\"audio\",\"game\":\"Pixel Game Maker MV\",\"bridgeVersion\":\"pgmmv-1\","
            "\"gameRoot\":\"%s\",\"token\":\"%s\",\"session\":\"%s\",\"eventId\":%u,"
            "\"playbackId\":\"p%u\",\"audioKind\":\"%s\",\"audioName\":\"%s\","
            "\"audioAction\":\"%s\",\"loop\":%s,\"loopIndex\":%u,\"durationMs\":%u}",
            root, token, session, ++event_id, play->serial, play->kind, escaped,
            start ? "start" : "stop", play->loop ? "true" : "false", play->round, ms);
        if (written > 0 && (size_t)written < sizeof queue[0]) ++count;
    }
    ReleaseSRWLockExclusive(&queue_lock);
    SetEvent(ready);
}

static void enable_events(void) {
    wchar_t path[MAX_PATH], config[MAX_PATH];
    char utf8[MAX_PATH * 3];
    DWORD length = GetModuleFileNameW(NULL, path, ARRAYSIZE(path));
    if (!length || length >= ARRAYSIZE(path)) return;
    wchar_t *separator = wcsrchr(path, L'\\');
    if (!separator) return;
    *separator = 0;
    if (!WideCharToMultiByte(CP_UTF8, 0, path, -1, utf8, sizeof utf8, NULL, NULL)
        || !json_escape(utf8, root, sizeof root)) return;
    if (swprintf(config, ARRAYSIZE(config), L"%ls\\.dglab-heal\\event.cfg", path) < 0) return;
    FILE *file = _wfopen(config, L"rb");
    if (!file) return;
    unsigned number = 0;
    int fields = fscanf(file, "%u %128[0123456789abcdefABCDEF]", &number, token);
    fclose(file);
    if (fields != 2 || number < 1024 || number > 65535 || strlen(token) < 32) return;
    port = (unsigned short)number;
    FILETIME now;
    GetSystemTimeAsFileTime(&now);
    snprintf(session, sizeof session, "heal-%lu-%08lx%08lx", (unsigned long)GetCurrentProcessId(),
             (unsigned long)now.dwHighDateTime, (unsigned long)now.dwLowDateTime);
    ready = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (ready) {
        HANDLE thread = CreateThread(NULL, 0, send_messages, NULL, 0, NULL);
        if (thread) CloseHandle(thread);
        else { CloseHandle(ready); ready = NULL; }
    }
}

static BOOL CALLBACK initialize(PINIT_ONCE once, void *param, void **context) {
    (void)once; (void)param; (void)context;
    HMODULE library = GetModuleHandleW(L"libcocos2d.dll");
    if (!library) library = LoadLibraryW(L"libcocos2d.dll");
    if (!library) return FALSE;
#define RESOLVE(field, type, symbol) engine.field = (type)GetProcAddress(library, SYMBOL_##symbol)
    RESOLVE(play, PlayFn, heal_play);
    RESOLVE(stop, AudioIdFn, heal_stop);
    RESOLVE(pause, AudioIdFn, heal_pause);
    RESOLVE(pause_all, AudioAllFn, heal_pause_all);
    RESOLVE(resume, AudioIdFn, heal_resume);
    RESOLVE(resume_all, AudioAllFn, heal_resume_all);
    RESOLVE(seek, SeekFn, heal_seek);
    RESOLVE(state, StateFn, getState);
    RESOLVE(duration, FloatFn, getDuration);
    RESOLVE(position, FloatFn, getCurrentTime);
    RESOLVE(loop, LoopFn, isLoop);
    RESOLVE(director, DirectorFn, heal_director);
    RESOLVE(delta, DeltaFn, heal_delta);
#undef RESOLVE
    owner = GetCurrentThreadId();
    enable_events();
#ifdef HEAL_SMOKE
    smoke_trace(ready ? "initialized" : "event setup failed", (int)owner);
#endif
    return TRUE;
}

static void setup(void) { InitOnceExecuteOnce(&initialized, initialize, NULL, NULL); }
static bool monitoring(void) { return ready && owner == GetCurrentThreadId(); }

static const char *category_prefix(const char *name, size_t length) {
    if ((length >= 5 && !_strnicmp(name, "voice", 5)) || (length >= 8 && !_strnicmp(name, "dialogue", 8))) return "voice";
    if ((length >= 3 && !_strnicmp(name, "bgm", 3)) || (length >= 5 && !_strnicmp(name, "music", 5))) return "bgm";
    if ((length >= 3 && !_strnicmp(name, "sfx", 3)) || (length >= 2 && !_strnicmp(name, "se", 2)) ||
        (length >= 6 && !_strnicmp(name, "effect", 6))) return "se";
    return NULL;
}

static const char *identify(const GameString *path, char *name, size_t capacity, bool loop) {
    if (!path || !path->size || path->size > 8192 || path->capacity < path->size) return NULL;
    const char *start = path->capacity < sizeof path->data.small ? path->data.small : path->data.heap;
    if (!start) return NULL;
    const char *end = start + path->size;
    const char *kind = NULL;
    for (const char *p = start; p < end; ++p) {
        if (*p != '/' && *p != '\\') continue;
        size_t size = (size_t)(p - start);
        if (size == 2 || size == 3 || size == 5 || size == 6 || size == 7 || size == 8) {
            const char *dir_kind = category_prefix(start, size);
            if (dir_kind) kind = dir_kind;
        }
        start = p + 1;
    }
    size_t length = (size_t)(end - start);
    if (length <= 4 || length - 4 >= capacity || (_strnicmp(end - 4, ".ogg", 4)
        && _strnicmp(end - 4, ".wav", 4) && _strnicmp(end - 4, ".mp3", 4))) return NULL;
    length -= 4;
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, start, (int)length, NULL, 0)) return NULL;
    for (size_t i = 0; i < length; ++i)
        if ((unsigned char)start[i] < 32 || start[i] == ':') return NULL;
    memcpy(name, start, length);
    name[length] = 0;
    if (!kind) kind = category_prefix(name, length);
    return kind ? kind : loop ? "bgm" : "se";
}

static void finish(Playback *play) {
    if (play->emitted) emit(play, false, 0);
    play->used = false;
}

static Playback *find(int id) {
    for (size_t i = 0; i < ARRAYSIZE(active); ++i)
        if (active[i].used && active[i].audio_id == id) return &active[i];
    return NULL;
}

static void sample(Playback *play) {
    int state = engine.state(play->audio_id);
    if (state < 0) { finish(play); return; }
    if (state == 0) return;
    if (state == 2) {
        if (play->emitted) emit(play, false, 0);
        play->emitted = false;
        play->paused = true;
        return;
    }
    float position = engine.position(play->audio_id);
    float duration = engine.duration(play->audio_id);
    if (duration > 0 && isfinite(duration)) play->duration = duration;
    if (!(position >= 0) || !isfinite(position)) position = play->position;
    play->loop = engine.loop(play->audio_id);
    if (!play->emitted) {
        if (play->paused) { play->serial = ++serial; play->round = 0; play->paused = false; }
        play->emitted = true;
        emit(play, true, play->duration - position);
    } else if (play->loop && !play->reset_position && position + .008f < play->position) {
        ++play->round;
        emit(play, true, play->duration - position);
    }
    play->reset_position = false;
    play->position = position;
}

#ifdef HEAL_SMOKE
static void smoke_tick(void);
static void smoke_path(const GameString *, float, float);
#endif

static void poll_audio(void) {
    if (!monitoring()) return;
    ULONGLONG now = GetTickCount64();
    if (now < poll_at) return;
    poll_at = now + 15;
    for (size_t i = 0; i < ARRAYSIZE(active); ++i)
        if (active[i].used) sample(&active[i]);
#ifdef HEAL_SMOKE
    smoke_tick();
#endif
}

int __cdecl heal_play(const GameString *path, bool loop, float volume, float argument1,
                      float *argument2, float argument3, const void *profile) {
    setup();
    int id = engine.play(path, loop, volume, argument1, argument2, argument3, profile);
#ifdef HEAL_SMOKE
    smoke_trace("play", id);
#endif
    if (!monitoring() || id < 0) return id;
    Playback play = { .used = true, .loop = loop, .audio_id = id };
    play.kind = identify(path, play.name, sizeof play.name, loop);
    if (!play.kind) return id;
#ifdef HEAL_SMOKE
    smoke_path(path, argument1, argument3);
#endif
    Playback *previous = find(id);
    if (previous) finish(previous);
    for (size_t i = 0; i < ARRAYSIZE(active); ++i) {
        if (!active[i].used) {
            play.serial = ++serial;
            active[i] = play;
            sample(&active[i]);
            break;
        }
    }
    return id;
}

void __cdecl heal_stop(int id) {
    setup();
    engine.stop(id);
    Playback *play = monitoring() ? find(id) : NULL;
    if (play) finish(play);
}

void __cdecl heal_pause(int id) {
    setup(); engine.pause(id);
    Playback *play = monitoring() ? find(id) : NULL;
    if (play) sample(play);
}

void __cdecl heal_resume(int id) {
    setup(); engine.resume(id);
    Playback *play = monitoring() ? find(id) : NULL;
    if (play) sample(play);
}

void __cdecl heal_pause_all(void) { setup(); engine.pause_all(); poll_audio(); }
void __cdecl heal_resume_all(void) { setup(); engine.resume_all(); poll_audio(); }

bool __cdecl heal_seek(int id, float time) {
    setup();
    bool changed = engine.seek(id, time);
    Playback *play = changed && monitoring() ? find(id) : NULL;
    if (play) play->reset_position = true;
    return changed;
}

void *__cdecl heal_director(void) { setup(); void *result = engine.director(); poll_audio(); return result; }

float __fastcall heal_delta(const void *director, void *unused) {
    (void)unused;
    setup();
    float result = engine.delta(director);
    poll_audio();
    return result;
}

#ifdef HEAL_SMOKE
#include "../../tests/HealSmoke.h"
#endif

BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, void *reserved) {
    (void)module; (void)reserved;
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    wchar_t path[MAX_PATH];
    DWORD length = GetModuleFileNameW(NULL, path, ARRAYSIZE(path));
    if (!length || length >= ARRAYSIZE(path)) return TRUE;
    wchar_t *base = wcsrchr(path, L'\\');
    if (!base || _wcsicmp(base + 1, L"Game.exe")) return TRUE;
    unsigned char *image = (unsigned char *)GetModuleHandleW(NULL);
    const struct { const char *symbol; void *address; } redirects[] = {
#define REDIRECT(name) {SYMBOL_##name, (void *)name}
        REDIRECT(heal_play), REDIRECT(heal_stop), REDIRECT(heal_pause), REDIRECT(heal_pause_all),
        REDIRECT(heal_resume), REDIRECT(heal_resume_all), REDIRECT(heal_seek),
        REDIRECT(heal_director), REDIRECT(heal_delta)
#undef REDIRECT
    };
    const IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)image;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew < 64 || dos->e_lfanew > 4096) return TRUE;
    const IMAGE_NT_HEADERS32 *nt = (IMAGE_NT_HEADERS32 *)(image + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE || nt->FileHeader.Machine != IMAGE_FILE_MACHINE_I386) return TRUE;
    DWORD size = nt->OptionalHeader.SizeOfImage;
    IMAGE_DATA_DIRECTORY imports = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!imports.VirtualAddress || imports.VirtualAddress >= size || imports.Size > size - imports.VirtualAddress) return TRUE;
    IMAGE_IMPORT_DESCRIPTOR *items = (IMAGE_IMPORT_DESCRIPTOR *)(image + imports.VirtualAddress);
    void **slots[ARRAYSIZE(redirects)] = {0};
    for (DWORD d = 0; d < imports.Size / sizeof *items && items[d].Name; ++d) {
        IMAGE_IMPORT_DESCRIPTOR entry = items[d];
        if (entry.Name > size - 16 || _strnicmp((const char *)image + entry.Name, "libcocos2d.dll", 15)) continue;
        for (DWORD i = 0; entry.OriginalFirstThunk && entry.FirstThunk && i < 16000; ++i) {
            size_t lookup = (size_t)entry.OriginalFirstThunk + i * 4u, offset = (size_t)entry.FirstThunk + i * 4u;
            if (lookup > size - 4 || offset > size - 4) break;
            DWORD target = *(DWORD *)(image + lookup);
            if (!target) break;
            if (target & IMAGE_ORDINAL_FLAG32 || target > size - 3) continue;
            const char *symbol = (const char *)image + target + 2;
            for (unsigned h = 0; h < ARRAYSIZE(redirects); ++h) {
                size_t length = strlen(redirects[h].symbol) + 1;
                if (length <= size - target - 2 && !memcmp(symbol, redirects[h].symbol, length))
                    slots[h] = (void **)(image + offset);
            }
        }
    }
    if (!slots[0] || !slots[1] || !(slots[7] || slots[8])) return TRUE;
    for (unsigned i = 0; i < ARRAYSIZE(redirects); ++i) {
        void **slot = slots[i];
        if (!slot) continue;
        DWORD protection;
        if (!VirtualProtect(slot, sizeof *slot, PAGE_READWRITE, &protection)) return FALSE;
        *slot = redirects[i].address;
        VirtualProtect(slot, sizeof *slot, protection, &protection);
    }
    return TRUE;
}
