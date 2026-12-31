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
#include <sys/stat.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <stddef.h>
#include <pthread.h>
#include <stdlib.h>
static int glow_socket(void){
 int fd=socket(AF_UNIX,SOCK_DGRAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0);
 struct sockaddr_un a={.sun_family=AF_UNIX};
 const char *name="ags-glow-10000";
 memcpy(a.sun_path+1,name,strlen(name));
 if(fd>=0 && bind(fd,(struct sockaddr*)&a,offsetof(struct sockaddr_un,sun_path)+1+strlen(name))<0){close(fd);return -1;}
 return fd;
}
#define check(x) if(!(x)){fprintf(stderr,"FAIL line %d %s egl=%x gl=%x\n",__LINE__,SDL_GetError(),eglGetError(),glGetError());exit(2);}
static enum AVPixelFormat fmt(AVCodecContext*c,const enum AVPixelFormat*f){return AV_PIX_FMT_DRM_PRIME;}
static void read_state_file(const char*path,char*out,size_t n){
 out[0]=0;
 FILE*f=fopen(path,"r");
 if(!f)return;
 if(fgets(out,(int)n,f)){
  for(size_t i=0;i<n;i++){if(out[i]==10||out[i]==13){out[i]=0;break;}if(!out[i])break;}
 }
 fclose(f);
}

static GLuint build_prog(const char*vs,const char*fs){
 // Compile with status checks: a silent shader failure used to render nothing.
 GLuint p=glCreateProgram();
 GLuint v=glCreateShader(GL_VERTEX_SHADER),f=glCreateShader(GL_FRAGMENT_SHADER);
 glShaderSource(v,1,&vs,NULL);glCompileShader(v);
 glShaderSource(f,1,&fs,NULL);glCompileShader(f);
 GLint ok=1;
 glGetShaderiv(v,GL_COMPILE_STATUS,&ok);
 if(!ok){char lg[1200];glGetShaderInfoLog(v,1200,0,lg);fprintf(stderr,"FAIL vertex shader: %s\n",lg);}
 glGetShaderiv(f,GL_COMPILE_STATUS,&ok);
 if(!ok){char lg[1200];glGetShaderInfoLog(f,1200,0,lg);fprintf(stderr,"FAIL fragment shader: %s\n",lg);}
 glAttachShader(p,v);glAttachShader(p,f);
 glBindAttribLocation(p,0,"a");
 glLinkProgram(p);
 glGetProgramiv(p,GL_LINK_STATUS,&ok);
 if(!ok){char lg[1200];glGetProgramInfoLog(p,1200,0,lg);fprintf(stderr,"FAIL link: %s\n",lg);glDeleteProgram(p);return 0;}
 return p;
}

static void draw_strip(GLint u_glow,GLint u_icon,float icon,const char*which,char active,float gx,float gy,float r,float x,float y,float w,float h){
 // A1: only the strip under the finger gets the glow, A2: the top strip shows
 // the current mode icon. Both live in the strip shader, so no extra draw.
 glUniform1f(u_icon,icon);
 if(active&&active==which[0])glUniform3f(u_glow,gx,gy,r);else glUniform3f(u_glow,0,0,0);
 glScissor((GLint)x,(GLint)y,(GLint)w,(GLint)h);
 glDrawArrays(GL_TRIANGLE_STRIP,0,4);
}


// Decode on a dedicated thread into a 1-frame newest-wins slot so V4L2 dmabuf
// releases and SwapWindow never stall bitstream intake into parser/V4L2 queues.
static pthread_mutex_t mt_mtx=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t mt_cond=PTHREAD_COND_INITIALIZER;
static AVFrame *mt_slot=NULL;
static int mt_full=0,mt_stop=0,mt_skip=0,mt_dec=0,mt_in=0;
static AVCodecContext *mc=NULL;
static AVCodecParserContext *mp=NULL;
static AVPacket *mpkt=NULL;

static void mt_collect(AVCodecContext *c,AVFrame **fp){
 AVFrame *f=*fp;
 while(avcodec_receive_frame(c,f)>=0){
  __sync_fetch_and_add(&mt_dec,1);
  pthread_mutex_lock(&mt_mtx);
  AVFrame *sw=mt_slot;mt_slot=f;f=sw;*fp=sw;
  if(mt_full)mt_skip++;
  mt_full=1;pthread_cond_signal(&mt_cond);
  pthread_mutex_unlock(&mt_mtx);
  av_frame_unref(f);
 }
}

static void *mt_decoder(void *unused){
 (void)unused;
 AVFrame *f=av_frame_alloc();
 uint8_t *buf=malloc(16384+AV_INPUT_BUFFER_PADDING_SIZE);
 if(!f||!buf)exit(2);
 AVCodecContext *c=mc;AVCodecParserContext *p=mp;AVPacket *pkt=mpkt;
 for(;;){
  int n=(int)read(0,buf,16384);
  if(n<=0)break;
  memset(buf+n,0,AV_INPUT_BUFFER_PADDING_SIZE);
  int left=n;
  while(left){
   int b=av_parser_parse2(p,c,&pkt->data,&pkt->size,buf+n-left,left,AV_NOPTS_VALUE,AV_NOPTS_VALUE,0);
   if(b<0)exit(2);
   left-=b;
   if(!pkt->size)continue;
   __sync_fetch_and_add(&mt_in,1);
   int r=0;
   for(;;){
    r=avcodec_send_packet(c,pkt);
    if(r==AVERROR(EAGAIN)){mt_collect(c,&f);continue;}
    break;
   }
   if(r<0)exit(2);
   mt_collect(c,&f);
  }
 }
 free(buf);av_frame_unref(f);
 pthread_mutex_lock(&mt_mtx);mt_stop=1;pthread_cond_signal(&mt_cond);pthread_mutex_unlock(&mt_mtx);
 return NULL;
}

int main(int argc,char**argv){
const AVCodec *d=avcodec_find_decoder_by_name("h264_v4l2m2m"); check(d)
AVCodecContext*c=avcodec_alloc_context3(d);c->flags|=AV_CODEC_FLAG_LOW_DELAY;c->width=1280;c->height=800;c->get_format=fmt;
av_opt_set_int(c->priv_data,"num_capture_buffers",32,0);check(!avcodec_open2(c,d,NULL))
AVCodecParserContext*p=av_parser_init(AV_CODEC_ID_H264);check(p)
AVPacket*pkt=av_packet_alloc(); AVFrame*f=av_frame_alloc(),*old=av_frame_alloc(),*old2=av_frame_alloc();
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
static const char*bs_v="attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
static const char*bs_f_plain=
 "precision mediump float;void main(){vec2 p=floor(gl_FragCoord.xy*0.2);"
 "float t=mod(p.x+p.y,2.0),q=mod(p.x-p.y+16.0,2.0);"
 "float v=mix(0.05,0.11,t*q+(1.0-t)*(1.0-q)*0.5);gl_FragColor=vec4(v,v,v,1.0);}";
static const char*bs_f_glow=
 "#ifdef GL_FRAGMENT_PRECISION_HIGH\nprecision highp float;\n#else\nprecision mediump float;\n#endif\n"
 "uniform float u_b;uniform vec3 u_g;uniform float u_icon;\n"
 "float tri(vec2 p,vec2 a,vec2 b,vec2 c){vec2 v0=b-a;vec2 v1=c-a;vec2 v2=p-a;\n"
 "float d00=dot(v0,v0);float d01=dot(v0,v1);float d11=dot(v1,v1);\n"
 "float d20=dot(v2,v0);float d21=dot(v2,v1);\n"
 "float den=d00*d11-d01*d01;float v=(d11*d20-d01*d21)/den;float w=(d00*d21-d01*d20)/den;\n"
 "return step(0.0,v)*step(0.0,w)*step(v+w,1.0);}\n"
 "void main(){vec2 p=floor(gl_FragCoord.xy*0.2);\n"
 "float t=mod(p.x+p.y,2.0),q=mod(p.x-p.y+16.0,2.0);\n"
 "float v=mix(0.05,0.11,t*q+(1.0-t)*(1.0-q)*0.5)+u_b;\n"
 "if(u_g.z>0.0){float d=length(gl_FragCoord.xy-u_g.xy);v+=0.30*max(0.0,1.0-d/u_g.z);}\n"
 "if(u_icon>0.5&&gl_FragCoord.y>760.0){\n"
 "vec2 s=(gl_FragCoord.xy-vec2(640.0,780.0))/16.0;float m=0.0;\n"
 "if(u_icon<1.5||u_icon>2.5){\n"
 "float body=step(abs(s.x+0.63),0.19)*step(abs(s.y),0.24);\n"
 "float cone=step(-0.48,s.x)*step(s.x,-0.08)*step(abs(s.y),0.24+(s.x+0.48)*0.95);\n"
 "vec2 q=s-vec2(0.45,0.0);float crossmark=step(abs(abs(q.x)-abs(q.y)),0.085)*step(max(abs(q.x),abs(q.y)),0.26);\n"
 "float d=length(s+vec2(0.16,0.0));float waves=step(abs(s.y),s.x+0.03)*step(min(abs(d-0.49),abs(d-0.83)),0.064);\n"
 "m=max(max(body,cone),u_icon>2.5?crossmark:waves);}\n"
 "else{m=tri(s,vec2(-0.5,-0.62),vec2(0.56,0.0),vec2(-0.5,0.62));}\n"
 "v=mix(v,0.93,m);}\n"
 "gl_FragColor=vec4(v,v,v,1.0);}";
GLuint bprog=build_prog(bs_v,bs_f_glow);
if(!bprog){fprintf(stderr,"strip shader failed, using plain fallback\n");bprog=build_prog(bs_v,bs_f_plain);}
check(bprog);
glUseProgram(bprog);check(!glGetError())
float v[]={-1,-1,1,-1,-1,1,1,1};glVertexAttribPointer(0,2,GL_FLOAT,0,0,v);glEnableVertexAttribArray(0);
GLint u_bright=glGetUniformLocation(bprog,"u_b");
GLint u_glow=glGetUniformLocation(bprog,"u_g");
GLint u_icon=glGetUniformLocation(bprog,"u_icon");
GLuint tex;glGenTextures(1,&tex);glBindTexture(GL_TEXTURE_EXTERNAL_OES,tex);
glTexParameteri(GL_TEXTURE_EXTERNAL_OES,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
#define IN_CHUNK 16384
uint8_t buf[IN_CHUNK+AV_INPUT_BUFFER_PADDING_SIZE];int n,count=0,in=0;Uint64 start=0,last_hb=SDL_GetTicks64();
char active_strip[32]={0},edge_target[16]={0};Uint64 state_at=0,glow_at=0;
int glow_fd=glow_socket(),muted=0,edge=0;
FILE *trace=getenv("AGS_TRACE")?fopen("/run/user/10000/usb-display/frames.txt","a"):NULL;
int skip=0,decoded=0,ema_bytes=0;
AVFrame *lf=av_frame_alloc();
mc=c;mp=p;mpkt=pkt;mt_slot=av_frame_alloc();
pthread_t th;
check(pthread_create(&th,NULL,mt_decoder,NULL)==0)
for(;;){
 pthread_mutex_lock(&mt_mtx);
 while(!mt_full && !mt_stop)pthread_cond_wait(&mt_cond,&mt_mtx);
 if(!mt_full && mt_stop){pthread_mutex_unlock(&mt_mtx);break;}
 AVFrame *sw=lf;lf=mt_slot;mt_slot=sw;mt_full=0;
 pthread_mutex_unlock(&mt_mtx);
 Uint64 rx=SDL_GetPerformanceCounter();
 Uint64 done=rx,now=SDL_GetTicks64();
check(lf->format==AV_PIX_FMT_DRM_PRIME)
AVDRMFrameDescriptor*a=(void*)lf->data[0]; AVDRMLayerDescriptor*l=&a->layers[0];
if(!count)fprintf(stderr,"PRIME %.4s %dx%d planes %d objects %d pitch %ld offset %ld\n",(char*)&l->format,lf->width,lf->height,l->nb_planes,a->nb_objects,l->planes[0].pitch,l->planes[1].offset);
check(l->nb_planes==2)
#define PL(i) EGL_DMA_BUF_PLANE##i##_FD_EXT,a->objects[l->planes[i].object_index].fd,EGL_DMA_BUF_PLANE##i##_OFFSET_EXT,l->planes[i].offset,EGL_DMA_BUF_PLANE##i##_PITCH_EXT,l->planes[i].pitch
EGLint attr[]={EGL_WIDTH,lf->width,EGL_HEIGHT,lf->height,EGL_LINUX_DRM_FOURCC_EXT,l->format,PL(0),PL(1),EGL_NONE};
EGLImageKHR im=create(e,EGL_NO_CONTEXT,EGL_LINUX_DMA_BUF_EXT,NULL,attr);check(im)
edge=0;char lease[8]={0};
read_state_file("/run/user/10000/ags-edge-mode",lease,sizeof lease);
edge=lease[0]=='1';
// A1/A2 state is polled at 5 Hz, never read per frame.
Uint64 tick_now=SDL_GetTicks64();
if(tick_now-state_at>100){
 state_at=tick_now;
 read_state_file("/run/user/10000/ags-edge-target",edge_target,sizeof(edge_target));
}
if(glow_fd>=0){
 char msg[32];ssize_t got;
 for(int i=0;i<64&&(got=recv(glow_fd,msg,sizeof(msg)-1,0))>0;i++){
  msg[got]=0;
  if(msg[0]=='M'){muted=msg[1]=='1';continue;}
  memcpy(active_strip,msg,got+1);glow_at=tick_now;
 }
}
if(!edge||tick_now-glow_at>1500)active_strip[0]=0;
if(edge){
 // Draw only the 4 border strips (~194k px instead of 1M full-screen shader).
 // Top/bottom 40px, left/right 64px -> inner 1152x720 keeps 16:10 aspect.
 char gs=0;float gx=0,gy=0;
 if(active_strip[0]){char s0[16]={0};float ax=0,ay=0;if(sscanf(active_strip,"%15s %f %f",s0,&ax,&ay)==3){gs=s0[0];gx=ax;gy=800.0f-ay;}}
 float icon=strcmp(edge_target,"video")==0?2.0f:(muted?3.0f:1.0f);
 glViewport(0,0,1280,800);glUseProgram(bprog);glEnable(GL_SCISSOR_TEST);
 glUniform1f(u_bright,0.0f);
 draw_strip(u_glow,u_icon,icon,"top",gs,gx,gy,46.0f,0,760,1280,40);
 draw_strip(u_glow,u_icon,icon,"bottom",gs,gx,gy,46.0f,0,0,1280,40);
 draw_strip(u_glow,u_icon,icon,"left",gs,gx,gy,46.0f,0,40,64,720);
 draw_strip(u_glow,u_icon,icon,"right",gs,gx,gy,46.0f,1216,40,64,720);
 glDisable(GL_SCISSOR_TEST);
 glViewport(64,40,1152,720);glUseProgram(prog);
}else{glViewport(0,0,1280,800);glUseProgram(prog);}
bind(GL_TEXTURE_EXTERNAL_OES,im);glDrawArrays(GL_TRIANGLE_STRIP,0,4);check(!glGetError())
// Release previous dmabufs after two swaps so V4L2 can reuse them safely without blocking render.
SDL_GL_SwapWindow(w);
if(trace)fprintf(trace,"%d %d %llu %llu %llu %llu\n",decoded,skip,
 (unsigned long long)rx,(unsigned long long)done,(unsigned long long)SDL_GetPerformanceCounter(),
 (unsigned long long)SDL_GetPerformanceFrequency());
// Keep two rendered frames referenced so V4L2 only reuses dmabufs after two swaps (no per-frame glFinish).
destroy(e,im);av_frame_unref(old2);av_frame_move_ref(old2,old);av_frame_move_ref(old,lf);SDL_PumpEvents();
if(!start)start=now;count++;in=mt_in;skip=mt_skip;decoded=mt_dec;if(now-last_hb>=500){
    last_hb=now;
    printf("%d %d %d %lu\n",in,count,skip,(unsigned long)(now-start)); fflush(stdout);
    if(trace)fflush(trace);
}
}
glFinish();fprintf(stderr,"input %d swaps %d ms %lu\n",in,count,SDL_GetTicks64()-start);SDL_Quit();}
