#
# Copyright 2023 Splunk Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
import json
from io import BytesIO
from types import SimpleNamespace
from unittest import mock

import pytest
from splunklib.binding import HTTPError

from solnlib import conf_manager, utils
from solnlib.soln_exceptions import (
    InvalidHostnameError,
    InvalidPortError,
    ConfManagerException,
    ConfStanzaNotExistException,
)


@pytest.mark.parametrize(
    "failed_submits, status, succeeds",
    [
        pytest.param(4, 403, False, id="permission-denied"),
        pytest.param(1, 503, True, id="transient-failure"),
    ],
)
def test_update_preserves_encrypted_values_on_retry(
    monkeypatch, failed_submits, status, succeeds
):
    account = "account"
    expected_credentials = {
        "access_token": "test-access-token",
        "client_secret": "test-client-secret",
    }
    original = {**expected_credentials, "disabled": "0", "appName": "test_app"}
    payload = original.copy()
    encrypt_keys = list(expected_credentials)
    expected_payload = dict.fromkeys(
        encrypt_keys, conf_manager.ConfFile.ENCRYPTED_TOKEN
    )
    expected_payload["disabled"] = "0"

    error = HTTPError(
        SimpleNamespace(
            status=status, reason="Test failure", body=BytesIO(), headers={}
        )
    )
    stanza = mock.Mock(name="stanza")
    stanza.name = account
    stanza.content = expected_payload.copy()
    stanza.submit.side_effect = [error] * failed_submits + [None]
    config = mock.Mock()
    config.list.return_value = [stanza]
    credentials = mock.Mock()
    monkeypatch.setattr(
        conf_manager, "CredentialManager", mock.Mock(return_value=credentials)
    )
    monkeypatch.setattr(utils.time, "sleep", lambda _: None)
    conf = conf_manager.ConfFile("test_conf", config, "test_session", "test_app")

    if succeeds:
        conf.update(account, payload, encrypt_keys)
    else:
        with pytest.raises(HTTPError) as raised:
            conf.update(account, payload, encrypt_keys)
        assert raised.value.status == status

    attempts = failed_submits + int(succeeds)
    assert payload == original
    assert stanza.submit.call_args_list == [mock.call(expected_payload)] * attempts
    assert [
        (call.args[0], json.loads(call.args[1]))
        for call in credentials.set_password.call_args_list
    ] == [(account, expected_credentials)] * attempts

    credentials.get_password.return_value = credentials.set_password.call_args.args[1]
    reader = conf_manager.ConfFile("test_conf", config, "test_session", "test_app")
    readback = reader.get(account)
    assert {key: readback[key] for key in expected_credentials} == expected_credentials


@mock.patch.object(conf_manager, "ConfManager")
def test_get_log_level_when_error_getting_conf(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    mock_conf_manager.get_conf.side_effect = ConfManagerException
    expected_log_level = "INFO"

    log_level = conf_manager.get_log_level(
        logger=mock.MagicMock(),
        session_key="session_key",
        app_name="app_name",
        conf_name="conf_name",
    )

    assert expected_log_level == log_level


@mock.patch.object(conf_manager, "ConfManager")
def test_get_log_level_with_custom_values(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    mock_conf_manager.get_conf.return_value = {"my_logger": {"my_field": "DEBUG"}}
    expected_log_level = "DEBUG"

    log_level = conf_manager.get_log_level(
        logger=mock.MagicMock(),
        session_key="session_key",
        app_name="app_name",
        conf_name="conf_name",
        log_stanza="my_logger",
        log_level_field="my_field",
    )

    assert log_level == expected_log_level


@mock.patch.object(conf_manager, "ConfManager")
def test_get_log_level_with_no_logging_stanza(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    mock_conf_manager.get_conf.return_value = mock.MagicMock()
    mock_conf_manager.get_conf.return_value.get.side_effect = (
        ConfStanzaNotExistException
    )
    logger = mock.MagicMock()
    expected_log_level = "INFO"

    log_level = conf_manager.get_log_level(
        logger=logger,
        session_key="session_key",
        app_name="app_name",
        conf_name="conf_name",
        log_stanza="my_logger",
        log_level_field="my_field",
    )

    assert log_level == expected_log_level
    assert logger.error.call_count == 1


@mock.patch.object(conf_manager, "ConfManager")
def test_get_log_level_with_default_fields(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    mock_conf_manager.get_conf.return_value = {"logging": {"loglevel": "WARN"}}
    expected_log_level = "WARN"

    log_level = conf_manager.get_log_level(
        logger=mock.MagicMock(),
        session_key="session_key",
        app_name="app_name",
        conf_name="conf_name",
    )

    assert log_level == expected_log_level


@mock.patch.object(conf_manager, "ConfManager")
def test_get_proxy_dict_with_default_fields(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    mock_conf_manager.get_conf.return_value = {
        "proxy": {
            "proxy_enabled": "",
            "proxy_type": "http",
            "proxy_url": "",
            "proxy_port": "",
            "proxy_username": "",
            "proxy_password": "",
            "proxy_rdns": "",
        }
    }

    expected_proxy_dict = {
        "proxy_enabled": "",
        "proxy_type": "http",
        "proxy_url": "",
        "proxy_port": "",
        "proxy_username": "",
        "proxy_password": "",
        "proxy_rdns": "",
    }

    proxy_dict = conf_manager.get_proxy_dict(
        logger=mock.MagicMock(),
        session_key="session_key",
        app_name="app_name",
        conf_name="conf_name",
    )

    assert proxy_dict == expected_proxy_dict


@mock.patch.object(conf_manager, "ConfManager")
def test_get_proxy_dict_with_custom_stanza_name(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    # Mock configuration with a different stanza name, e.g., "custom_stanza"
    mock_conf_manager.get_conf.return_value = {
        "custom_stanza": {
            "proxy_enabled": "",
            "proxy_type": "http",
            "proxy_url": "",
            "proxy_port": "",
            "proxy_username": "",
            "proxy_password": "",
            "proxy_rdns": "",
        }
    }

    expected_proxy_dict = {
        "proxy_enabled": "",
        "proxy_type": "http",
        "proxy_url": "",
        "proxy_port": "",
        "proxy_username": "",
        "proxy_password": "",
        "proxy_rdns": "",
    }

    proxy_dict = conf_manager.get_proxy_dict(
        logger=mock.MagicMock(),
        session_key="session_key",
        app_name="app_name",
        conf_name="conf_name",
        proxy_stanza="custom_stanza",  # passed different stanza name
    )

    assert proxy_dict == expected_proxy_dict


@mock.patch.object(conf_manager, "ConfManager")
def test_get_proxy_dict_invalid_port(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    # Mock return value for the "proxy" stanza
    mock_conf_manager.get_conf.return_value = {
        "proxy": {
            "proxy_enabled": "",
            "proxy_type": "http",
            "proxy_url": "example.com",
            "proxy_port": "invalid_port",  # Invalid port
            "proxy_username": "",
            "proxy_password": "",
            "proxy_rdns": "",
        }
    }

    with pytest.raises(InvalidPortError, match="The provided port is not valid."):
        conf_manager.get_proxy_dict(
            logger=mock.MagicMock(),
            session_key="session_key",
            app_name="app_name",
            conf_name="conf_name",
            proxy_port="proxy_port",  # Check for invalid port
        )


@mock.patch.object(conf_manager, "ConfManager")
def test_get_proxy_dict_invalid_hostname(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    # Mock return value for the "proxy" stanza
    mock_conf_manager.get_conf.return_value = {
        "proxy": {
            "proxy_enabled": "",
            "proxy_type": "http",
            "proxy_url": "invalid_host",  # Invalid hostname
            "proxy_port": "8080",
            "proxy_username": "",
            "proxy_password": "",
            "proxy_rdns": "",
        }
    }

    with pytest.raises(
        InvalidHostnameError, match="The provided hostname is not valid."
    ):
        conf_manager.get_proxy_dict(
            logger=mock.MagicMock(),
            session_key="session_key",
            app_name="app_name",
            conf_name="conf_name",
            proxy_host="proxy_url",  # Check for invalid hostname
        )


@mock.patch.object(conf_manager, "ConfManager")
def test_get_proxy_dict_conf_manager_exception(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    mock_conf_manager.get_conf.side_effect = ConfManagerException

    with pytest.raises(
        ConfManagerException, match="Failed to fetch configuration file 'conf_name'."
    ):
        conf_manager.get_proxy_dict(
            logger=mock.MagicMock(),
            session_key="session_key",
            app_name="app_name",
            conf_name="conf_name",
        )


@mock.patch.object(conf_manager, "ConfManager")
def test_get_proxy_dict_conf_stanza_exception(mock_conf_manager_class):
    mock_conf_manager = mock_conf_manager_class.return_value
    mock_conf_manager.get_conf.return_value.get.side_effect = (
        ConfStanzaNotExistException
    )
    with pytest.raises(
        ConfStanzaNotExistException,
        match="Failed to fetch 'custom_stanza' from the configuration file 'conf_name'. ",
    ):
        conf_manager.get_proxy_dict(
            logger=mock.MagicMock(),
            session_key="session_key",
            app_name="app_name",
            conf_name="conf_name",
            proxy_stanza="custom_stanza",
        )
