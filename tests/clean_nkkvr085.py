"""Clean NKKVR-085 from DB."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'backend'))
from db import get_session
from models import Folder, Video, Preview, VideoActor

s = get_session()
f = s.query(Folder).filter(Folder.name == 'NKKVR-085').first()
if f:
    vids = s.query(Video).filter(Video.folder_id == f.id).all()
    for v in vids:
        print(f'  Deleting video: {v.filename}')
        s.delete(v)
    s.delete(f)
    s.commit()
    print(f'Cleaned folder NKKVR-085 + {len(vids)} videos')
else:
    print('Folder NKKVR-085 not found in DB')
s.close()
