/* Local alarm subscription. Never forwards SDK payloads, pictures or serials. */
#include <signal.h>

static volatile sig_atomic_t events_running=1;
static void events_stop(int signal_number) { (void)signal_number; events_running=0; }
static BOOL events_callback(LONG command,void *sender,char *data,DWORD size,void *context) {
    (void)sender; (void)context;
    if(command==0x4000 && data && size>=4) {
        DWORD type; memcpy(&type,data,4);
        if(type<=30) {
            printf("EZVIZ_EVENT {\"kind\":\"alarm\",\"command\":16384,\"alarm_type\":%u}\n",type);
            fflush(result_output);
        }
    }
    return 1;
}
static void events_exception(DWORD type,LONG user,LONG handle,void *context) {
    (void)user; (void)handle; (void)context;
    if(type==0x8002 || type==0x8006 || type==0x8044 || type==0x8046) {
        printf("EZVIZ_EVENT {\"kind\":\"disconnected\",\"sdk_error\":%u}\n",type);
        fflush(result_output);
    }
}
static int listen_events(LONG user,void *sdk,void *crypto,const char identity[24]) {
    uint8_t device[180]={0}, digest[32]; DWORD size=180, returned=0;
    memcpy(device,&size,4);
    unsigned char *(*sha256)(const unsigned char*,size_t,unsigned char*)=dlsym(crypto,"SHA256");
    if(!sha256) return fatal("symbols",0);
    if(!get_config(user,1100,-1,device,sizeof(device),&returned) || returned!=180)
        return fatal("events_identity",last_error());
    sha256(device+44,strnlen((char*)device+44,48),digest);
    char fingerprint[25];
    for(unsigned i=0;i<12;i++) snprintf(fingerprint+i*2,3,"%02x",digest[i]);
    if(memcmp(fingerprint,identity,24)) return fatal("events_identity",0);
    BOOL (*callback)(BOOL(*)(LONG,void*,char*,DWORD,void*),void*)=dlsym(sdk,"NET_DVR_SetDVRMessageCallBack_V31");
    LONG (*setup)(LONG)=dlsym(sdk,"NET_DVR_SetupAlarmChan_V30");
    BOOL (*close_alarm)(LONG)=dlsym(sdk,"NET_DVR_CloseAlarmChan_V30");
    BOOL (*exceptions)(DWORD,void*,void(*)(DWORD,LONG,LONG,void*),void*)=dlsym(sdk,"NET_DVR_SetExceptionCallBack_V30");
    if(!callback || !setup || !close_alarm) return fatal("events_unsupported",0);
    if(!callback(events_callback,NULL)) return fatal("events_unsupported",last_error());
    if(exceptions) exceptions(0,NULL,events_exception,NULL);
    LONG alarm=setup(user);
    if(alarm<0) return fatal("events_unsupported",last_error());
    signal(SIGTERM,events_stop); signal(SIGINT,events_stop);
    events_running=1;
    printf("EZVIZ_EVENT {\"kind\":\"ready\",\"device_id\":\"%s\"}\n",fingerprint); fflush(result_output);
    unsigned elapsed=0;
    while(events_running) {
        sleep(1);
        if(++elapsed%15==0) {
            printf("EZVIZ_EVENT {\"kind\":\"heartbeat\"}\n"); fflush(result_output);
        }
    }
    close_alarm(alarm);
    return 0;
}
