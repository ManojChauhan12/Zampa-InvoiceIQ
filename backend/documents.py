"""Extract text page by page; retain page images for multimodal verification."""
import fitz
import cv2
import numpy as np
import pytesseract
from PIL import Image
from io import BytesIO

def extract(path):
    pages=[]; images=[]
    def ocr(im):
        gray=cv2.cvtColor(np.array(im.convert('RGB')),cv2.COLOR_RGB2GRAY)
        gray=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
        return pytesseract.image_to_string(gray,timeout=30)
    def add(im,text):
        im.thumbnail((1800,1800)); buf=BytesIO(); im.save(buf,format='JPEG',quality=85)
        images.append(buf.getvalue()); pages.append(f'PAGE {len(pages)+1}:\n{text}')
    if str(path).endswith('.pdf'):
        with fitz.open(path) as doc:
            if doc.is_encrypted or not 1<=len(doc)<=10: raise ValueError('PDF must be unlocked and have 1–10 pages')
            for page in doc:
                scale=min(2,1800/max(page.rect.width,page.rect.height))
                pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
                im=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
                text=page.get_text().strip(); add(im,text if len(text)>=40 else ocr(im))
    else:
        with Image.open(path) as im:
            if im.width*im.height>25_000_000: raise ValueError('Image too large')
            im=im.convert('RGB'); im.thumbnail((2200,2200)); add(im,ocr(im))
    return '\n'.join(pages),images
