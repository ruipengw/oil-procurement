import os,subprocess
def checkpoint(n,force=False):
    if os.getenv("V15_REMOTE_CHECKPOINT")!="1" or (not force and n%10): return
    def git(*args): subprocess.run(["git",*args],check=True)
    git("add","data")
    if subprocess.run(["git","diff","--cached","--quiet"]).returncode==0: return
    git("commit","-m","V1.5 incremental data checkpoint")
    git("push")
