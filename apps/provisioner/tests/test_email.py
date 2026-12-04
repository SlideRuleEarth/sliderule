from moto.core import DEFAULT_ACCOUNT_ID
from moto.ses.models import ses_backends
import os
import provisioner

def test_email():
    assert provisioner.send_email("SlideRule Provisioner Test", "Hello World")
    sent = ses_backends[DEFAULT_ACCOUNT_ID][os.environ["AWS_DEFAULT_REGION"]].sent_messages[-1] # recorded by the fake SES
    assert sent.source == provisioner.SUPPORT_EMAIL
    assert sent.destinations == {"ToAddresses": [provisioner.ALERT_EMAIL]}
    assert sent.subject == "SlideRule Provisioner Test"
