#define GL_GLEXT_PROTOTYPES
#include <SDL2/SDL.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext_drm.h>
#include <libavutil/opt.h>
#include <unistd.h>
#include <sys/ioctl.h>
#define check(x) if(!(x)){fprintf(stderr,"FAIL line %d %s egl=%x gl=%x\n",__LINE__,SDL_GetError(),eglGetError(),glGetError());exit(2);}
static enum AVPixelFormat fmt(AVCodecContext*c,const enum AVPixelFormat*f){return AV_PIX_FMT_DRM_PRIME;}
int main(int argc,char**argv){
const AVCodec *d=avcodec_find_decoder_by_name("h264_v4l2m2m"); check(d)
AVCodecContext*c=avcodec_alloc_context3(d);c->flags|=AV_CODEC_FLAG_LOW_DELAY;c->width=1280;c->height=800;c->get_format=fmt;
av_opt_set_int(c->priv_data,"num_capture_buffers",32,0);check(!avcodec_open2(c,d,NULL))
AVCodecParserContext*p=av_parser_init(AV_CODEC_ID_H264);check(p)
AVPacket*pkt=av_packet_alloc(); AVFrame*f=av_frame_alloc(),*old=av_frame_alloc();
SDL_SetHint(SDL_HINT_VIDEO_X11_FORCE_EGL,"1");check(!SDL_Init(SDL_INIT_VIDEO))
SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_ES);
SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,2);
SDL_Window*w=SDL_CreateWindow("Venus USB",0,0,1280,800,SDL_WINDOW_OPENGL|SDL_WINDOW_FULLSCREEN_DESKTOP);
check(w && SDL_GL_CreateContext(w))
SDL_ShowCursor(SDL_DISABLE); SDL_DisableScreenSaver();
int swap_req=argc>1?atoi(argv[1]):1;
SDL_GL_SetSwapInterval(swap_req);
fprintf(stderr,"swap interval req=%d actual=%d\n",swap_req,SDL_GL_GetSwapInterval());
EGLDisplay e=eglGetCurrentDisplay();check(e)
PFNEGLCREATEIMAGEKHRPROC create=(void*)eglGetProcAddress("eglCreateImageKHR");
PFNEGLDESTROYIMAGEKHRPROC destroy=(void*)eglGetProcAddress("eglDestroyImageKHR");
PFNGLEGLIMAGETARGETTEXTURE2DOESPROC bind=(void*)eglGetProcAddress("glEGLImageTargetTexture2DOES");
check(create&&destroy&&bind)
GLuint prog=glCreateProgram();
const char*s[]={"attribute vec2 a; varying vec2 uv;void main(){gl_Position=vec4(a,0.,1.);uv=a*vec2(.5,-.5)+.5;}","#extension GL_OES_EGL_image_external : require\nprecision mediump float;varying vec2 uv;uniform samplerExternalOES t;void main(){gl_FragColor=texture2D(t,uv);}"};
for(int i=0;i<2;i++){GLuint sh=glCreateShader(i?GL_FRAGMENT_SHADER:GL_VERTEX_SHADER);glShaderSource(sh,1,s+i,NULL);glCompileShader(sh);glAttachShader(prog,sh);}
glBindAttribLocation(prog,0,"a");glLinkProgram(prog);glUseProgram(prog);check(!glGetError())
GLuint bprog=glCreateProgram();
const char*bs[]={"attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}",
 "precision mediump float;void main(){vec2 p=floor(gl_FragCoord.xy*0.2);"
 "float t=mod(p.x+p.y,2.0),q=mod(p.x-p.y+16.0,2.0);"
 "float v=mix(0.05,0.11,t*q+(1.0-t)*(1.0-q)*0.5);gl_FragColor=vec4(v,v,v,1.0);}"};
for(int i=0;i<2;i++){GLuint sh=glCreateShader(i?GL_FRAGMENT_SHADER:GL_VERTEX_SHADER);glShaderSource(sh,1,bs+i,NULL);glCompileShader(sh);glAttachShader(bprog,sh);}
glBindAttribLocation(bprog,0,"a");glLinkProgram(bprog);glUseProgram(bprog);check(!glGetError())
float v[]={-1,-1,1,-1,-1,1,1,1};glVertexAttribPointer(0,2,GL_FLOAT,0,0,v);glEnableVertexAttribArray(0);
GLuint tex;glGenTextures(1,&tex);glBindTexture(GL_TEXTURE_EXTERNAL_OES,tex);
glTexParameteri(GL_TEXTURE_EXTERNAL_OES,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
#define IN_CHUNK 16384
uint8_t buf[IN_CHUNK+AV_INPUT_BUFFER_PADDING_SIZE];int n,count=0,in=0;Uint64 start=0,last_hb=SDL_GetTicks64();
FILE *trace=getenv("AGS_TRACE")?fopen("/run/user/10000/usb-display/frames.txt","a"):NULL;
int skip=0,decoded=0,ema_bytes=0;
do{n=read(0,buf,IN_CHUNK);Uint64 rx=SDL_GetPerformanceCounter();check(n>=0) memset(buf+n,0,AV_INPUT_BUFFER_PADDING_SIZE);
int left=n;do{
int b=av_parser_parse2(p,c,&pkt->data,&pkt->size,buf+n-left,left,AV_NOPTS_VALUE,AV_NOPTS_VALUE,0);check(b>=0)left-=b;
if(!pkt->size && n)continue;
again: if(pkt->size)in++;
int r=avcodec_send_packet(c,pkt->size?pkt:NULL);check(r>=0)
while((r=avcodec_receive_frame(c,f))>=0){
Uint64 now=SDL_GetTicks64(),done=SDL_GetPerformanceCounter();
decoded++;
if(!start)start=now;
int pipe_bytes=0;ioctl(0,FIONREAD,&pipe_bytes);
ema_bytes=(ema_bytes*3+pipe_bytes)/4;
// Skip display only on sustained backlog (EMA), ignoring transient TCP chunk bursts.
if(ema_bytes>45000){
    ++skip;av_frame_unref(f);
    if(now-last_hb>=500){last_hb=now;printf("%d %d %d %lu\n",in,count,skip,(unsigned long)(now-start));fflush(stdout);}
    continue;
}
check(f->format==AV_PIX_FMT_DRM_PRIME)
AVDRMFrameDescriptor*a=(void*)f->data[0]; AVDRMLayerDescriptor*l=&a->layers[0];
if(!count)fprintf(stderr,"PRIME %.4s %dx%d planes %d objects %d pitch %ld offset %ld\n",(char*)&l->format,f->width,f->height,l->nb_planes,a->nb_objects,l->planes[0].pitch,l->planes[1].offset);
check(l->nb_planes==2)
#define PL(i) EGL_DMA_BUF_PLANE##i##_FD_EXT,a->objects[l->planes[i].object_index].fd,EGL_DMA_BUF_PLANE##i##_OFFSET_EXT,l->planes[i].offset,EGL_DMA_BUF_PLANE##i##_PITCH_EXT,l->planes[i].pitch
EGLint attr[]={EGL_WIDTH,f->width,EGL_HEIGHT,f->height,EGL_LINUX_DRM_FOURCC_EXT,l->format,PL(0),PL(1),EGL_NONE};
EGLImageKHR im=create(e,EGL_NO_CONTEXT,EGL_LINUX_DMA_BUF_EXT,NULL,attr);check(im)
int edge=access("/run/user/10000/ags-edge-mode",F_OK)==0;
if(edge){
 // Draw only the 4 border strips (~194k px instead of 1M full-screen shader).
 // Top/bottom 40px, left/right 64px -> inner 1152x720 keeps 16:10 aspect.
 glViewport(0,0,1280,800);glUseProgram(bprog);glEnable(GL_SCISSOR_TEST);
 glScissor(0,760,1280,40);glDrawArrays(GL_TRIANGLE_STRIP,0,4);
 glScissor(0,0,1280,40);glDrawArrays(GL_TRIANGLE_STRIP,0,4);
 glScissor(0,40,64,720);glDrawArrays(GL_TRIANGLE_STRIP,0,4);
 glScissor(1216,40,64,720);glDrawArrays(GL_TRIANGLE_STRIP,0,4);
 glDisable(GL_SCISSOR_TEST);glViewport(64,40,1152,720);glUseProgram(prog);
}else{glViewport(0,0,1280,800);glUseProgram(prog);}
bind(GL_TEXTURE_EXTERNAL_OES,im);glDrawArrays(GL_TRIANGLE_STRIP,0,4);check(!glGetError())
// Do not recycle the DMA buffer until the GPU has finished sampling it.
glFinish();
SDL_GL_SwapWindow(w);
if(trace)fprintf(trace,"%d %d %llu %llu %llu %llu\n",decoded,skip,
 (unsigned long long)rx,(unsigned long long)done,(unsigned long long)SDL_GetPerformanceCounter(),
 (unsigned long long)SDL_GetPerformanceFrequency());
destroy(e,im);av_frame_unref(old);av_frame_move_ref(old,f);SDL_PumpEvents();
if(!start)start=now;count++;if(now-last_hb>=500){
    last_hb=now;
    printf("%d %d %d %lu\n",in,count,skip,(unsigned long)(now-start)); fflush(stdout);
    if(trace)fflush(trace);
}
}
if(!n && pkt->size){pkt->size=0;goto again;}
}while(left);}while(n);
glFinish();fprintf(stderr,"input %d swaps %d ms %lu\n",in,count,SDL_GetTicks64()-start);SDL_Quit();}
