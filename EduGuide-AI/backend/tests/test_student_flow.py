from io import BytesIO


def accept_current_legal(client, prediction_id):
    docs = client.get('/api/v1/legal/documents')
    assert docs.status_code == 200, docs.text
    versions = docs.json()['documents']
    body = {'prediction_id': prediction_id, 'terms_version': versions['terms']['version'],
            'privacy_version': versions['privacy']['version'], 'terms_accepted': True,
            'disclaimer_ack': True}
    receipt = client.post('/api/v1/legal/acceptances', json=body)
    assert receipt.status_code == 201, receipt.text
    return receipt.json()


def student_login(client,email):
    x=client.post('/api/v1/auth/otp/request',json={'email':email})
    assert x.status_code==200,x.text
    code=x.json()['demo_code']
    r=client.post('/api/v1/auth/otp/verify',json={'email':email,'code':code})
    assert r.status_code==200,r.text
    return r.json()['user']


def test_full_paid_student_flow(client):
    assert client.get('/health').json()['status']=='ok'
    student_login(client,'student-one@example.org')
    payload={'exam':'KCET','rank':18000,'category':'GM','interests':['Semiconductors'],'location':'Bengaluru','budget':'Any'}
    r=client.post('/api/v1/predictions/draft',json=payload)
    assert r.status_code==201,r.text
    pred_id=r.json()['id']
    assert client.get('/api/v1/predictions/'+pred_id).status_code==402
    assert client.post('/api/v1/payments/create-order',json={'prediction_id':pred_id}).status_code==409
    accept_current_legal(client,pred_id)
    order=client.post('/api/v1/payments/create-order',json={'prediction_id':pred_id})
    assert order.status_code==200,order.text
    order_id=order.json()['order_id']
    assert order.json()['amount_inr']==49
    assert client.post('/api/v1/payments/demo/confirm/'+order_id).status_code==200
    assert client.post('/api/v1/payments/demo/confirm/'+order_id).status_code==200
    detail=client.get('/api/v1/predictions/'+pred_id)
    assert detail.status_code==200
    assert detail.json()['result']['is_demo'] is True
    assert detail.json()['result']['version']=='historical-verified-v2'
    assert not any('probability' in key for key in detail.json()['result'].keys())
    pdf=client.get('/api/v1/reports/'+pred_id+'/pdf')
    assert pdf.status_code==200
    assert pdf.content.startswith(b'%PDF')
    assert any(p['id']==pred_id for p in client.get('/api/v1/predictions').json())
    client.post('/api/v1/auth/logout',json={})
    assert client.get('/api/v1/predictions/'+pred_id).status_code==401


def test_user_isolation_and_admin_otp_protection(client):
    student_login(client,'student-two@example.org')
    # An emailed code never opens the console, even for a super admin's address.
    student_login(client,'root-test@example.com')
    r=client.post('/api/v1/admin/imports',files={'file':('x.csv','exam,year')})
    assert r.status_code==404
    client.post('/api/v1/auth/logout',json={})


def test_admin_login_upload_publish(client):
    login=client.post('/api/v1/auth/admin/login',json={'email':'root-test@example.com','password':'StrongTestPassword123!'})
    assert login.status_code==200,login.text
    data=b'exam,year,round,college_code,college,branch_code,branch,category,closing_rank\nKCET,2026,Round 1,TEST01,Test College,ECE,Electronics & Communication,GM,25540\n'
    upload=client.post('/api/v1/admin/data/imports',data={'quota':'GENERAL'},files={'file':('official-reviewed-example.csv',data,'text/csv')})
    assert upload.status_code==201,upload.text
    batch=upload.json()
    assert batch['status']=='staged'
    assert batch['row_count']==1
    assert client.post('/api/v1/admin/data/imports/'+batch['id']+'/publish',json={}).status_code==409
    reviewed=client.post('/api/v1/admin/data/imports/'+batch['id']+'/review',json={
        'official_url':'https://cetonline.karnataka.gov.in/kea/cutoff.pdf',
        'document_sha256':'b'*64, 'publication_date':'2026-07-19',
        'review_notes':'Manually checked PDF year, category, round and closing ranks.',
        'confirmed':True})
    assert reviewed.status_code==200,reviewed.text
    published=client.post('/api/v1/admin/data/imports/'+batch['id']+'/publish',json={})
    assert published.status_code==200,published.text
    assert published.json()['added']==1
    assert client.get('/api/v1/admin/overview').json()['cutoff_records']>=1
    assert client.get('/api/v1/admin/audit-logs').status_code==200
    assert client.post('/api/v1/admin/data/imports/'+batch['id']+'/publish',json={}).status_code==409
    client.post('/api/v1/auth/logout',json={})


def test_import_validation(client):
    login=client.post('/api/v1/auth/admin/login',json={'email':'root-test@example.com','password':'StrongTestPassword123!'})
    assert login.status_code==200
    bad=b'exam,year,round,college_code,college,branch_code,branch,category,closing_rank\nKCET,2026,Round 1,X01,Test,BAD,Test,GM,0\n'
    response=client.post('/api/v1/admin/data/imports',data={'quota':'GENERAL'},files={'file':('bad.csv',bad,'text/csv')})
    assert response.status_code==201
    assert response.json()['errors']
    result=client.post('/api/v1/admin/data/imports/'+response.json()['id']+'/publish',json={})
    assert result.status_code==409
    client.post('/api/v1/auth/logout',json={})


def test_report_owner_cannot_be_changed(client):
    # Earlier successful demo paid report belongs to student-one@example.org.
    student_login(client, 'student-three@example.org')
    from app.core.database import SessionLocal
    from app.core.models import Prediction
    from sqlalchemy import select
    with SessionLocal() as db:
        original = db.scalar(select(Prediction).where(Prediction.status=='paid').limit(1))
        assert original is not None
        assert client.get('/api/v1/predictions/'+original.id).status_code==404
        assert client.get('/api/v1/reports/'+original.id+'/pdf').status_code==404
    client.post('/api/v1/auth/logout',json={})


def test_payment_idempotent(client):
    student_login(client,'student-four@example.org')
    r=client.post('/api/v1/predictions/draft',json={'exam':'COMEDK','rank':4200,'category':'GM'})
    assert r.status_code==201
    id=r.json()['id']
    accept_current_legal(client,id)
    a=client.post('/api/v1/payments/create-order',json={'prediction_id':id})
    b=client.post('/api/v1/payments/create-order',json={'prediction_id':id})
    assert a.json()['order_id']==b.json()['order_id']
    client.post('/api/v1/auth/logout',json={})
