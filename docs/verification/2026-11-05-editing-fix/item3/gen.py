# 合成ファイルを作る。顧客図面は使わない
import sys
def pdf(path,total):
    objs=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
          b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>"]
    out=b"%PDF-1.4\n"; offs=[]
    for i,o in enumerate(objs,1):
        offs.append(len(out)); out+=f"{i} 0 obj\n".encode()+o+b"\nendobj\n"
    pad=max(0,total-len(out)-200)
    out+=b"%"+b"p"*(pad-2)+b"\n" if pad>2 else b""
    x=len(out); out+=b"xref\n0 4\n0000000000 65535 f \n"+b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out+=f"trailer << /Size 4 /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    open(path,'wb').write(out)
pdf(sys.argv[1]+'/small.pdf',4096)
pdf(sys.argv[1]+'/p12_6.pdf',int(12.6*1024*1024))
pdf(sys.argv[1]+'/p100.pdf',100*1024*1024)
