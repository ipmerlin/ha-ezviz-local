/* Test the actual native read/modify/write path without vendor SDK/camera. */
#define _POSIX_C_SOURCE 200809L
#include <dlfcn.h>
#include <assert.h>
static void *fake_symbol(void *,const char *);
#define dlsym fake_symbol
#define main reader_main
#include "../native/reader.c"
#undef main
#undef dlsym

static uint8_t current_image[152], baseline[152];
static int sets, gets, mode;
static DWORD test_error(void) { return 23; }
static unsigned char *test_sha(const unsigned char *p,size_t n,unsigned char *out) {
    assert(n==4 && !memcmp(p,"TEST",4)); memset(out,1,32); return out;
}
static BOOL test_get(LONG user,DWORD command,LONG channel,void *out,DWORD size,DWORD *returned) {
    (void)user; assert(channel==-1);
    if(command==1100) {
        assert(size==180); memset(out,0,size);
        memcpy((char*)out+44,"TEST",4);
        const char *model=mode==2?"OTHER":mode==7?"CS-CV206-B0-31WFR":"CS-CV216-A0-31WFR";
        memcpy((char*)out+140,model,strlen(model)+1);
    } else {
        assert(command==1067 && size==152); gets++;
        if(mode==3) return 0;
        memcpy(out,current_image,size);
    }
    *returned=size; return 1;
}
static BOOL test_set(LONG user,DWORD command,LONG channel,void *in,DWORD size) {
    (void)user; assert(command==1068 && channel==-1 && size==152); sets++;
    if(mode==4) return 0;
    if(mode!=5) memcpy(current_image,in,size);
    if(mode==6) current_image[100]^=1;
    return 1;
}
static void *fake_symbol(void *handle,const char *name) {
    (void)handle;
    if(!strcmp(name,"NET_DVR_SetDVRConfig")) return test_set;
    if(!strcmp(name,"SHA256")) return test_sha;
    return NULL;
}
static void reset(void) {
    memset(current_image,0x55,sizeof(current_image));
    current_image[4]=48; current_image[9]=0xa6;
    memcpy(baseline,current_image,sizeof(baseline));
    sets=gets=mode=0;
}
int main(void) {
    result_output=tmpfile(); assert(result_output);
    get_config=test_get; last_error=test_error;
    const char *identity="010101010101010101010101";
    int changed=0;
    reset(); assert(!apply_setting(1,NULL,NULL,identity,1,49,&changed));
    assert(changed && sets==1 && gets==2 && current_image[4]==49);
    current_image[4]=48; assert(!memcmp(current_image,baseline,sizeof(baseline)));
    reset(); assert(!apply_setting(1,NULL,NULL,identity,1,48,&changed)); assert(!changed && sets==0);
    reset(); assert(!apply_setting(1,NULL,NULL,identity,12,1,&changed)); assert(current_image[9]==0xa7);
    reset(); assert(!apply_setting(1,NULL,NULL,identity,9,60,&changed)); assert(current_image[116]==1);
    reset(); mode=7; assert(!apply_setting(1,NULL,NULL,identity,1,49,&changed)); assert(sets==1);
    reset(); assert(apply_setting(1,NULL,NULL,identity,1,101,&changed)); assert(sets==0 && gets==0);
    reset(); assert(apply_setting(1,NULL,NULL,"000000000000000000000000",1,49,&changed)); assert(!sets);
    for(int failure=2;failure<=6;failure++) {
        reset(); mode=failure;
        assert(apply_setting(1,NULL,NULL,identity,1,49,&changed));
        if(failure<=3) assert(!sets);
    }
    Setting field;
    assert(!setting(255,1,&field)); assert(!setting(9,55,&field));
    assert(!setting(10,3,&field)); assert(!setting(6,0,&field));
    assert(!setting(10,1,&field)); assert(!setting(13,1,&field)); assert(!setting(11,2,&field));
    char alarm_payload[64]={0}; DWORD alarm_type=3;
    memcpy(alarm_payload,&alarm_type,4); memcpy(alarm_payload+4,"private-sdk-payload",19);
    events_callback(0x4000,NULL,alarm_payload,sizeof(alarm_payload),NULL);
    fflush(result_output); rewind(result_output);
    char output[8192]={0}; fread(output,1,sizeof(output)-1,result_output);
    assert(strstr(output,"\"kind\":\"alarm\",\"command\":16384,\"alarm_type\":3"));
    assert(!strstr(output,"private-sdk-payload"));
    fclose(result_output); return 0;
}
