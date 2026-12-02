/* SPDX-License-Identifier: MIT
 * Isolated SDK adapter. Only whitelisted image fields may be written.
 * Vendor headers and binaries are not included. ABI types are fixed-width.
 */
#define _POSIX_C_SOURCE 200809L
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef int32_t BOOL;
typedef int32_t LONG;
typedef uint32_t DWORD;
typedef struct {
    char address[129]; uint8_t transport; uint16_t port;
    char username[64], password[64];
    void *callback, *userdata;
    int32_t asynchronous;
    uint8_t proxy_type, utc, login_mode, https;
    int32_t proxy_id;
    uint8_t reserved[120];
} Login;
_Static_assert(sizeof(Login)==416, "x86-64 SDK login ABI required");

static FILE *result_output;
#define printf(...) fprintf(result_output, __VA_ARGS__)
#define putchar(c) fputc((c), result_output)

static DWORD (*last_error)(void);
static BOOL (*get_config)(LONG,DWORD,LONG,void*,DWORD,DWORD*);
static int first_config=1, first_error=1;
static struct { const char *name; DWORD code; } errors[8];
static unsigned error_count;
static int fatal(const char *kind,DWORD code);

/* Fixed CV216 CAMERAPARAMCFG ABI; never accept arbitrary commands/offsets. */
typedef struct { unsigned offset, width, minimum, maximum, mask; } Setting;
static int setting(unsigned id, uint32_t value, Setting *out) {
    static const Setting fields[] = {
        {0,0,0,0,0}, {4,1,0,100,0}, {5,1,0,100,0}, {6,1,0,100,0},
        {7,1,0,100,0}, {12,1,0,100,0}, {32,4,20,1000000,0},
        {72,1,0,2,0}, {118,1,0,3,0}, {116,1,50,60,0},
        {20,1,1,13,0}, {52,1,0,1,0}, {9,1,0,1,1}, {44,1,0,1,0}
    };
    if(!id || id>=sizeof(fields)/sizeof(fields[0])) return 0;
    if(id==10 || id==13) return 0; /* Rejected/ignored on both tested models. */
    *out=fields[id];
    if(value<out->minimum || value>out->maximum) return 0;
    if(id==9 && value!=50 && value!=60) return 0;
    if(id==10 && value!=1 && value!=2 && value!=4 && value!=5 && value!=8 && value!=13) return 0;
    return 1;
}

static uint32_t field_value(const uint8_t *image,unsigned id,Setting field) {
    uint32_t value=0;
    memcpy(&value,image+field.offset,field.width);
    if(field.mask) value=(value&field.mask)?1:0;
    if(id==9) value=value==0?50:value==1?60:0;
    return value;
}

static int apply_setting(LONG user,void *sdk,void *crypto,const char *identity,
                         unsigned id,uint32_t value,int *changed) {
    Setting field;
    if(!setting(id,value,&field)) return fatal("write_request",0);
    BOOL (*set_config)(LONG,DWORD,LONG,void*,DWORD)=dlsym(sdk,"NET_DVR_SetDVRConfig");
    unsigned char *(*sha256)(const unsigned char*,size_t,unsigned char*)=dlsym(crypto,"SHA256");
    if(!set_config || !sha256) return fatal("symbols",0);
    uint8_t device[180]={0}, image[152]={0}, updated[152], after[152]={0}, digest[32];
    DWORD size=sizeof(device), returned=0;
    memcpy(device,&size,4);
    if(!get_config(user,1100,-1,device,sizeof(device),&returned) || returned!=sizeof(device))
        return fatal("write_identity",last_error());
    if(strncmp((char*)device+140,"CS-CV216-A0-31WFR",24) &&
       strncmp((char*)device+140,"CS-CV206-B0-31WFR",24)) return fatal("write_model",0);
    sha256(device+44,strnlen((char*)device+44,48),digest);
    char fingerprint[25];
    for(unsigned i=0;i<12;i++) snprintf(fingerprint+i*2,3,"%02x",digest[i]);
    if(memcmp(fingerprint,identity,24)) return fatal("write_identity",0);
    size=sizeof(image); memcpy(image,&size,4);
    if(!get_config(user,1067,-1,image,sizeof(image),&returned) || returned!=sizeof(image))
        return fatal("write_read",last_error());
    memcpy(updated,image,sizeof(updated));
    uint32_t raw=id==9?(value==50?0:1):value;
    if(field.mask) updated[field.offset]=(updated[field.offset]&~field.mask)|(raw?field.mask:0);
    else memcpy(updated+field.offset,&raw,field.width);
    *changed=memcmp(image,updated,sizeof(image))!=0;
    if(*changed && !set_config(user,1068,-1,updated,sizeof(updated))) return fatal("write_set",last_error());
    size=sizeof(after); memcpy(after,&size,4);
    if(!get_config(user,1067,-1,after,sizeof(after),&returned) || returned!=sizeof(after))
        return fatal("write_verify",last_error());
    if(field_value(after,id,field)!=value) return fatal("write_verify",0);
    /* A successful response must not conceal changes to unrelated bytes. */
    for(unsigned i=0;i<sizeof(after);i++) {
        if(i>=field.offset && i<field.offset+field.width) {
            if(field.mask && ((after[i]^image[i])&~field.mask)) return fatal("write_side_effect",0);
        } else if(after[i]!=image[i]) return fatal("write_side_effect",0);
    }
    return 0;
}

static int read_exact(void *out, size_t count) {
    return fread(out,1,count,stdin)==count;
}
static int read_field(char *out, size_t capacity) {
    uint8_t len[2];
    if (!read_exact(len,2)) return 0;
    size_t size=(size_t)len[0] + ((size_t)len[1]<<8);
    if (!size || size>=capacity || !read_exact(out,size)) return 0;
    if (memchr(out,0,size)) return 0;
    out[size]=0; return 1;
}
static void wipe(void *ptr,size_t size) {
    volatile uint8_t *p=ptr;
    while(size--) *p++=0;
}
static int fatal(const char *kind,DWORD code) {
    printf("EZVIZ_RESULT {\"protocol\":1,\"fatal\":\"%s\",\"sdk_error\":%u}\n",kind,code);
    return 1;
}
static void encode(const uint8_t *in,size_t size) {
    static const char table[]="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    for(size_t i=0;i<size;i+=3) {
        uint32_t v=(uint32_t)in[i]<<16;
        if(i+1<size) v|=(uint32_t)in[i+1]<<8;
        if(i+2<size) v|=in[i+2];
        putchar(table[(v>>18)&63]); putchar(table[(v>>12)&63]);
        putchar(i+1<size?table[(v>>6)&63]:'='); putchar(i+2<size?table[v&63]:'=');
    }
}
static void config(LONG user,const char *name,DWORD command,LONG channel,DWORD size,DWORD limit) {
    uint8_t buffer[65536]={0}; DWORD returned=0;
    memcpy(buffer,&size,sizeof(size));
    if(!get_config(user,command,channel,buffer,sizeof(buffer),&returned)) {
        if(error_count<8) { errors[error_count].name=name; errors[error_count++].code=last_error(); }
        return;
    }
    if(returned>sizeof(buffer)) return;
    if(returned>limit) returned=limit; /* In particular: do not emit Wi-Fi keys. */
    printf("%s\"%s\":\"",first_config?"":",",name); first_config=0;
    encode(buffer,returned); putchar('"'); wipe(buffer,sizeof(buffer));
}

#include "events.h"

int main(int argc,char **argv) {
    int result_fd=dup(STDOUT_FILENO);
    if(result_fd<0 || !(result_output=fdopen(result_fd,"w"))) return 2;
    if(dup2(STDERR_FILENO,STDOUT_FILENO)<0) return 2;
    char magic[4], path[1024], identity[24]; uint8_t port_scan[3], write_data[5]; Login login={0};
    if(argc!=2 || strlen(argv[1])>240) return fatal("request",0);
    if(!read_exact(magic,4) || (memcmp(magic,"EZV1",4) && memcmp(magic,"EZV2",4) && memcmp(magic,"EZV3",4)) || !read_exact(port_scan,3)
       || !read_field(login.address,sizeof(login.address))
       || !read_field(login.username,sizeof(login.username))
       || !read_field(login.password,sizeof(login.password))) return fatal("request",0);
    login.port=(uint16_t)(port_scan[0]|((uint16_t)port_scan[1]<<8));
    if(!login.port || port_scan[2]>1) return fatal("request",0);
    int writing=!memcmp(magic,"EZV2",4), listening=!memcmp(magic,"EZV3",4), changed=0;
    uint32_t write_value=0;
    if(writing) {
        Setting field;
        if(!read_exact(identity,24) || !read_exact(write_data,5)) return fatal("write_request",0);
        memcpy(&write_value,write_data+1,4);
        if(!setting(write_data[0],write_value,&field) || port_scan[2]) return fatal("write_request",0);
    }
    if(listening) {
        if(port_scan[2] || !read_exact(identity,24)) return fatal("request",0);
        for(unsigned i=0;i<24;i++) if(!((identity[i]>='0' && identity[i]<='9') || (identity[i]>='a' && identity[i]<='f')))
            return fatal("request",0);
    }
    if(fgetc(stdin)!=EOF) return fatal("request",0);
    if(chdir(argv[1])) return fatal("load",0);
    /* Local SDK initialization options are not camera configuration writes. */
    const char *crypto_name="libcrypto.so.3", *ssl_name="libssl.so.3";
    snprintf(path,sizeof(path),"%s/%s",argv[1],crypto_name);
    if(access(path,R_OK)) { crypto_name="libcrypto.so.1.1"; ssl_name="libssl.so.1.1"; }
    snprintf(path,sizeof(path),"%s/%s",argv[1],crypto_name);
    void *crypto=dlopen(path,RTLD_NOW|RTLD_GLOBAL);
    snprintf(path,sizeof(path),"%s/%s",argv[1],ssl_name);
    void *ssl=dlopen(path,RTLD_NOW|RTLD_GLOBAL);
    snprintf(path,sizeof(path),"%s/libhcnetsdk.so",argv[1]);
    void *sdk=dlopen(path,RTLD_NOW|RTLD_GLOBAL);
    if(!sdk || !crypto || !ssl) { const char *error=dlerror(); if(error) fprintf(stderr,"SDK_LOAD_FAILURE: %s\n",error); wipe(&login,sizeof(login)); return fatal("load",0); }
    BOOL (*init)(void)=dlsym(sdk,"NET_DVR_Init");
    BOOL (*cleanup)(void)=dlsym(sdk,"NET_DVR_Cleanup");
    BOOL (*init_cfg)(DWORD,void*)=dlsym(sdk,"NET_DVR_SetSDKInitCfg");
    BOOL (*set_timeout)(DWORD,DWORD)=dlsym(sdk,"NET_DVR_SetConnectTime");
    LONG (*log_in)(Login*,void*)=dlsym(sdk,"NET_DVR_Login_V40");
    BOOL (*log_out)(LONG)=dlsym(sdk,"NET_DVR_Logout");
    last_error=dlsym(sdk,"NET_DVR_GetLastError");
    get_config=dlsym(sdk,"NET_DVR_GetDVRConfig");
    if(!init || !cleanup || !init_cfg || !set_timeout || !log_in || !log_out || !last_error || !get_config)
        return fatal("symbols",0);
    uint8_t component_path[384]={0};
    snprintf((char*)component_path,256,"%s/",argv[1]);
    init_cfg(2,component_path);
    snprintf(path,sizeof(path),"%s/%s",argv[1],crypto_name); init_cfg(3,path);
    snprintf(path,sizeof(path),"%s/%s",argv[1],ssl_name); init_cfg(4,path);
    if(!init()) return fatal("init",last_error());
    set_timeout(4000,1);
    uint8_t info[1024]={0}; LONG user=log_in(&login,info); wipe(&login,sizeof(login));
    if(user<0) { DWORD code=last_error(); cleanup(); return fatal("login",code); }
    if(listening) {
        int result=listen_events(user,sdk,crypto,identity);
        log_out(user); cleanup(); return result;
    }
    LONG channel=info[53]?info[53]:1;
    if(writing && apply_setting(user,sdk,crypto,identity,write_data[0],write_value,&changed)) {
        log_out(user); cleanup(); return 1;
    }
    fputs("EZVIZ_RESULT {\"protocol\":1,\"configs\":{",result_output);
    config(user,"device",1100,-1,180,180);
    config(user,"compression",1040,channel,116,116);
    config(user,"image",1067,-1,152,152);
    config(user,"wifi",307,-1,296,148);
    config(user,"wifi_status",310,-1,256,256);
    if(port_scan[2]) config(user,"wifi_aps",305,-1,1048,1048);
    fputs("},\"errors\":{",result_output);
    for(unsigned i=0;i<error_count;i++) {
        printf("%s\"%s\":%u",first_error?"":",",errors[i].name,errors[i].code); first_error=0;
    }
    fputs("}",result_output);
    if(writing) printf(",\"write\":{\"verified\":true,\"changed\":%s}",changed?"true":"false");
    fputs("}\n",result_output); fflush(result_output);
    log_out(user); cleanup(); dlclose(sdk); dlclose(ssl); dlclose(crypto);
    return 0;
}
