"""Retouch Studio 2.0.26: bounded RAM-only segmentation diagnostics, never photos.

Ownership views use nearest sampling; binary highlights use area>0 so a tiny
change survives downsampling. Counts are always at native source resolution.
These views observe outputs AFTER upstream SAM postprocessing, not raw logits.
"""
import cv2
import numpy as np
from people_worker import png

COLOURS = [(0, 190, 255), (255, 80, 170), (170, 110, 255), (255, 150, 30)]
REASONS = {'accepted':'прийнято', 'object_count':'не знайдено двох людей',
           'anchors':'недостатньо опор', 'mapping':'неоднозначне зіставлення',
           'unchanged':'немає дозволених змін', 'large_redraw':'надто велика зміна'}


class SeparationDiagnostics:
    def __init__(self, shape):
        self.height, self.width = shape
        scale = min(1., 1024 / max(shape))
        self.size = (max(1, round(self.width*scale)), max(1, round(self.height*scale)))
        self.stages = []
        self.contacts = []
        self.box_plans = []

    def small(self, mask, highlight=False):
        return cv2.resize(mask.astype(np.float32), self.size,
                          interpolation=cv2.INTER_AREA if highlight else cv2.INTER_NEAREST) > 0

    def ownership(self, key, title, masks, ids):
        self.stages.append((key, title, [self.small(m > 0) for m in masks], list(ids)))

    def highlight(self, key, title, mask, colour, count):
        image = np.zeros((self.size[1], self.size[0], 4), np.uint8)
        image[self.small(mask, True)] = (*colour, 205)
        self.stages.append({'key':key, 'title':title, 'overlay':png(image),
                            'pixels':int(count), 'legend':f'{title}: {int(count)} пікс. оригіналу. Підсвітка збільшена при зменшенні прев’ю.'})

    def contact(self, box, band, trace):
        # Work on the crop grid only, then project directly onto the bounded
        # preview. No native-photo-sized per-pass RGBA allocations.
        x0,y0,x1,y1 = box
        pw,ph = self.size
        a=max(0, int(np.floor(x0*pw/self.width))); b=min(pw, int(np.ceil(x1*pw/self.width)))
        c=max(0, int(np.floor(y0*ph/self.height))); d=min(ph, int(np.ceil(y1*ph/self.height)))
        image=np.zeros((ph,pw,4),np.uint8)
        roi=image[c:d,a:b]
        def paint(mask, colour):
            if mask is not None:
                small=cv2.resize(mask.astype(np.float32),(b-a,d-c),interpolation=cv2.INTER_AREA)>0
                roi[small]=(*colour,190)
        for anchor in trace['anchors']:
            paint(anchor,(0,210,150))
        paint(band,(0,150,255))
        paint(trace['domain'],(255,150,30))
        reason=trace['reason']
        self.contacts.append({'key':f'contact_{len(self.contacts)+1}',
            'title':f"Контакт {len(self.contacts)+1}: {REASONS[reason]}", 'overlay':png(image),
            'legend':'Зелене — опори зіставлення; синє — запланована смуга; помаранчеве — поточна область зіставлення. При ранній відмові перевірки ще не завершені. Остаточне застосування додатково захищає загальну маску, третю людину та попередні правки. Це не карта фактично змінених пікселів. Межі округлено для прев’ю.',
            'reason':reason, 'source_box':list(box)})

    def finish(self, people):
        # Use the FINAL displayed numbering, never crop-local IDs or input order.
        ordered=[p['sam31_id'] for p in people]
        views=[]
        for stage in self.stages:
            if isinstance(stage,dict):
                views.append(stage)
                continue
            key,title,masks,ids=stage
            image=np.zeros((self.size[1],self.size[0],4),np.uint8)
            occupancy=np.zeros(image.shape[:2],np.uint8)
            for mask,obj_id in zip(masks,ids):
                colour=COLOURS[ordered.index(obj_id)] if obj_id in ordered else (160,160,160)
                image[mask]=(*colour,155)
                occupancy += mask.astype(np.uint8)
            image[occupancy>1]=(255,235,0,220)
            views.append({'key':key,'title':title,'overlay':png(image),
                'legend':'№1 — блакитний; №2 — рожевий; №3 — фіолетовий; №4 — помаранчевий. Жовте — перетин; сіре — виявлення, відсутнє у фінальному списку. Без кольору — жодної маски. Номери відповідають фінальним цифрам над головами. Межі показано приблизно.'})
        if self.box_plans:
            frame=np.zeros((self.size[1],self.size[0],4),np.uint8)
            for plan in self.box_plans:
                obj_id=plan['sam31_id']
                colour=COLOURS[ordered.index(obj_id)] if obj_id in ordered else (160,160,160)
                x,y,w,h=plan['box']
                x0=max(0,min(self.size[0]-1,round(x*self.size[0])))
                y0=max(0,min(self.size[1]-1,round(y*self.size[1])))
                x1=max(x0,min(self.size[0]-1,round((x+w)*self.size[0])-1))
                y1=max(y0,min(self.size[1]-1,round((y+h)*self.size[1])-1))
                cv2.rectangle(frame,(x0,y0),(x1,y1),(*colour,230),2)
            views.append({'key':'box_frames','title':'9 · Автоматичні рамки запиту',
                'overlay':png(frame),'legend':'Кольори рамок відповідають фінальним номерам людей. Кожна рамка — окремий запит person з однією позитивною рамкою на незміненому фото, а не обрізання. Рамка — підказка моделі, не доказ власника руки.'})
        # Keep pipeline stages together, then explain each individual crop.
        return {'views':views+self.contacts, 'width':self.size[0], 'height':self.size[1],
                'note':'Знімок початкового розділення, до ручних правок. Початковий SAM тут уже після внутрішнього усунення перетинів. Наявність кольору не доводить правильного власника руки.'}
