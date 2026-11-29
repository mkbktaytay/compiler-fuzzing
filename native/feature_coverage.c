/* Exact native __AFL_BB_SHM_ID bitmap ABI: one global ID per instrumented PC.
 * Compiled without sanitizer coverage. Maps are generated from final ELF addresses. */
#define _GNU_SOURCE
#include <sys/shm.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned char *area;
static uintptr_t *keys;
static uint32_t *values;
static size_t mask;
static uint64_t misses;
__attribute__((constructor(101))) static void init_trace(void) {
 const char *env=getenv("__AFL_BB_SHM_ID"); if(!env)return;
 char name[4096]; ssize_t n=readlink("/proc/self/exe",name,sizeof(name)-8); if(n<0)return;
 memcpy(name+n,".covmap",8);
 FILE *f=fopen(name,"rb");if(!f)return;
 uint64_t count=0;if(fread(&count,sizeof(count),1,f)!=1){fclose(f);return;}
 size_t size=16;while(size<count*2)size*=2;mask=size-1;
 keys=calloc(size,sizeof(uintptr_t));values=calloc(size,sizeof(uint32_t));if(!keys||!values){fclose(f);return;}
 for(uint64_t i=0;i<count;i++){
  uint64_t pc;uint32_t id;
  if(fread(&pc,8,1,f)!=1||fread(&id,4,1,f)!=1)break;
  size_t k=(pc>>2)&mask;while(keys[k])k=(k+1)&mask;keys[k]=pc;values[k]=id;
 }
 fclose(f);void *p=shmat(atoi(env),0,0);if(p!=(void*)-1)area=p;
}
__attribute__((noinline)) void __sanitizer_cov_trace_pc(void) {
 if(!area)return;
 uintptr_t pc=(uintptr_t)__builtin_return_address(0);
 size_t k=(pc>>2)&mask;while(keys[k]&&keys[k]!=pc)k=(k+1)&mask;
 if(!keys[k]){misses++;return;}
 uint32_t id=values[k];__atomic_fetch_or(area+(id>>3),(unsigned char)(1u<<(id&7)),__ATOMIC_RELAXED);
}
__attribute__((destructor)) static void finish_trace(void) {
 const char *path=getenv("FEATUREFUZZ_MISSED_LOG");
 if(misses&&path){int fd=open(path,O_WRONLY|O_CREAT|O_APPEND,0600);if(fd>=0){char b[96];int n=snprintf(b,sizeof(b),"%ld %llu\n",(long)getpid(),(unsigned long long)misses);write(fd,b,n);close(fd);}}
}
