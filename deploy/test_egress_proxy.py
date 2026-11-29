import unittest
from unittest.mock import patch
import egress_proxy as p

class PolicyTests(unittest.TestCase):
    def test_restrict_destinations_and_ports(self):
        for host in ('www.aliexpress.com','acs.aliexpress.com','ae01.alicdn.com','www.aliexpress-media.com'):
            self.assertTrue(p.allowed_host(host))
        for host in ('localhost','127.0.0.1','example.com','aliexpress.com.evil.test','evilaliexpress.com'):
            self.assertFalse(p.allowed_host(host))
        with self.assertRaises(ValueError): p.target('www.aliexpress.com:80')
    def test_dns_resolution_must_be_public(self):
        with patch('socket.getaddrinfo', return_value=[(2,1,6,'',('192.168.1.1',443))]):
            with self.assertRaises(ValueError): p.target('www.aliexpress.com:443')
        with patch('socket.getaddrinfo', return_value=[(2,1,6,'',('93.184.216.34',443))]):
            self.assertEqual(p.target('www.aliexpress.com:443'),('93.184.216.34',443))

if __name__ == '__main__': unittest.main()
