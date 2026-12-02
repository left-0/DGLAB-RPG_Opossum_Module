#include <windows.h>
#include <stdio.h>
#include <string.h>

typedef struct lua_State lua_State;
typedef int (__cdecl *Callback)(lua_State *);
static HMODULE original;
static int (__cdecl *gettop)(lua_State *);
static int (__cdecl *type)(lua_State *,int);
static const char *(__cdecl *tolstring)(lua_State *,int,size_t *);
static void (__cdecl *pushvalue)(lua_State *,int);
static void (__cdecl *pushstring)(lua_State *,const char *);
static void (__cdecl *pushclosure)(lua_State *,Callback,int);
static void (__cdecl *insert)(lua_State *,int);
static void (__cdecl *call)(lua_State *,int,int);
static void (__cdecl *setfield)(lua_State *,int,const char *);
static void (__cdecl *rawset)(lua_State *,int);
static void (__cdecl *settable)(lua_State *,int);
static CRITICAL_SECTION lock;
static FILE *trace;

static void initialize(void) {
    if (original) return;
    original=GetModuleHandleA("_dglab_lua51.dll");
    if (!original) original=LoadLibraryA("_dglab_lua51.dll");
    if (!original) return;
#define API(variable,name) variable=(void *)GetProcAddress(original,name)
    API(gettop,"lua_gettop"); API(type,"lua_type"); API(tolstring,"lua_tolstring");
    API(pushvalue,"lua_pushvalue"); API(pushstring,"lua_pushstring");
    API(pushclosure,"lua_pushcclosure"); API(insert,"lua_insert");
    API(call,"lua_call"); API(setfield,"lua_setfield");
    API(rawset,"lua_rawset"); API(settable,"lua_settable");
    InitializeCriticalSection(&lock);
    CreateDirectoryA(".dglab-kawagoe",NULL);
    trace=fopen(".dglab-kawagoe/audio.tsv","wb");
    if (trace) { fprintf(trace,"DGLABKAWAGOE\t%lu-%llu\n",GetCurrentProcessId(),GetTickCount64()); fflush(trace); }
}

static int observe(lua_State *state) {
    int count=gettop(state);
    const char *name=tolstring(state,-10004,NULL);
    EnterCriticalSection(&lock);
    if (trace) {
        fprintf(trace,"%s",name ? name : "?");
        for (int index=1; index<=count; ++index) {
            int kind=type(state,index);
            if (kind!=3 && kind!=4) continue;
            size_t size=0;
            const char *value=tolstring(state,index,&size);
            fprintf(trace,"\t%d:",index);
            for (size_t k=0;k<size && k<2048;++k) fprintf(trace,"%02x",(unsigned char)value[k]);
        }
        fputc('\n',trace); fflush(trace);
    }
    LeaveCriticalSection(&lock);
    pushvalue(state,-10003);
    insert(state,1);
    call(state,count,-1);
    return gettop(state);
}

static void wrap(lua_State *state,const char *name) {
    if (name && type(state,-1)==6 &&
        (!strcmp(name,"_playmusic") || !strcmp(name,"_stopmusic") ||
         !strcmp(name,"_playsound") || !strcmp(name,"_stopsound") || !strcmp(name,"_fadesound") ||
         !strcmp(name,"_playvoice") || !strcmp(name,"_stopvoice") ||
         !strcmp(name,"_backvoice") || !strcmp(name,"_stopbackvoice") || !strcmp(name,"_fadevoice"))) {
        pushstring(state,name);
        pushclosure(state,observe,2);
    }
}

__declspec(dllexport) void __cdecl lua_setfield(lua_State *state,int index,const char *name) {
    initialize();
    if (!setfield) return;
    wrap(state,name);
    setfield(state,index,name);
}

__declspec(dllexport) void __cdecl lua_rawset(lua_State *state,int index) {
    initialize();
    if (!rawset) return;
    if (type(state,-2)==4) wrap(state,tolstring(state,-2,NULL));
    rawset(state,index);
}

__declspec(dllexport) void __cdecl lua_settable(lua_State *state,int index) {
    initialize();
    if (!settable) return;
    if (type(state,-2)==4) wrap(state,tolstring(state,-2,NULL));
    settable(state,index);
}

BOOL WINAPI DllMain(HINSTANCE instance,DWORD reason,LPVOID reserved) {
    (void)instance;(void)reserved;
    if (reason==DLL_PROCESS_DETACH && trace) fclose(trace);
    return TRUE;
}
