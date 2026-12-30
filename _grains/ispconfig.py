"""
ISPConfig Grain

This grain provides comprehensive ISPConfig configuration
information as grain data. Grains are static data collected
at minion startup, but can be refreshed with
saltutil.refresh_grains.
"""

import os
import re


def ispconfig():
    """
    Extract comprehensive ISPConfig configuration information from various
    ISPConfig files.

    Returns:
        dict: Dictionary containing grain data for ISPConfig configuration

    Example:
        {'ispconfig': {'version': '3.2.0',
         'database': {'name': 'db_name', 'host': 'localhost'},
         'services': ['apache', 'mysql']}}
    """
    grains = {"ispconfig": {}}

    # Get database configuration
    db_config = _get_db_config()
    grains["ispconfig"]["database"] = db_config

    # Get ISPConfig version
    version = _get_ispconfig_version()
    grains["ispconfig"]["version"] = version

    # Get configured services
    services = _get_configured_services()
    grains["ispconfig"]["services"] = services

    # Get other ISPConfig details
    ispconfig_config = _get_ispconfig_config()
    grains["ispconfig"]["config"] = ispconfig_config

    return grains


def _get_db_config():
    """Helper function to extract database configuration."""
    config_file_path = "/usr/local/ispconfig/server/lib/config.inc.php"

    if not os.path.exists(config_file_path):
        return {}

    try:
        with open(config_file_path, "r", encoding="utf-8") as file:
            content = file.read()

        config = {}

        # Extract database name
        pattern = r"\$conf\[['\"]db_database['\"]\]\s*=\s*['\"]([^'\"]+)['\"]"
        db_name_match = re.search(pattern, content)
        if db_name_match:
            config["name"] = db_name_match.group(1)
        else:
            db_name_alt_match = re.search(
                r"db_database['\"]\s*=>\s*['\"]([^'\"]+)['\"]", content
            )
            if db_name_alt_match:
                config["name"] = db_name_alt_match.group(1)

        # Extract database host
        pattern = r"\$conf\[['\"]db_host['\"]\]\s*=\s*['\"]([^'\"]+)['\"]"
        db_host_match = re.search(pattern, content)
        if db_host_match:
            config["host"] = db_host_match.group(1)
        else:
            db_host_alt_match = re.search(
                r"db_host['\"]\s*=>\s*['\"]([^'\"]+)['\"]", content
            )
            if db_host_alt_match:
                config["host"] = db_host_alt_match.group(1)

        # Extract database user
        pattern = r"\$conf\[['\"]db_user['\"]\]\s*=\s*['\"]([^'\"]+)['\"]"
        db_user_match = re.search(pattern, content)
        if db_user_match:
            config["user"] = db_user_match.group(1)
        else:
            db_user_alt_match = re.search(
                r"db_user['\"]\s*=>\s*['\"]([^'\"]+)['\"]", content
            )
            if db_user_alt_match:
                config["user"] = db_user_alt_match.group(1)

        # Extract database type (password intentionally excluded from grains
        # for security)
        pattern = r"\$conf\[['\"]db_type['\"]]\s*=\s*['\"]([^'\"]+)['\"]"
        db_type_match = re.search(pattern, content)
        if db_type_match:
            config["type"] = db_type_match.group(1)
        else:
            db_type_alt_match = re.search(
                r"db_type['\"]\s*=>\s*['\"]([^'\"]+)['\"]", content
            )
            if db_type_alt_match:
                config["type"] = db_type_alt_match.group(1)

        return config

    except IOError:
        return {}
    except Exception:
        return {}


def _get_ispconfig_version():
    """Helper function to extract ISPConfig version."""
    version_file_paths = [
        "/usr/local/ispconfig/server/lib/config.inc.php",  # Might be in config
        "/usr/local/ispconfig/ispconfig3/version.php",  # Standard version file
        "/usr/local/ispconfig/ispconfig3/lib/config.inc.php",  # Alt location
        "/usr/local/ispconfig/interface/lib/config.inc.php",  # Alt location
    ]

    for file_path in version_file_paths:
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as file:
                    content = file.read()

                # Look for the specific pattern: define('ISPC_APP_VERSION',
                # '3.2.11p1');
                pattern = (
                    r"define\s*\(\s*['\"]ISPC_APP_VERSION['\"]\s*,"
                    r"\s*['\"]([^'\"]+)['\"]\s*\)"
                )
                version_match = re.search(pattern, content)
                if version_match:
                    return version_match.group(1)

            except Exception:
                continue

    # If version file doesn't exist, try to get version from installed files
    try:
        # Check for ISPConfig installation directory
        ispconfig_dir = "/usr/local/ispconfig"
        if os.path.exists(ispconfig_dir):
            # Look for version in the main ISPConfig file
            main_file = os.path.join(
                ispconfig_dir, "ispconfig3", "lib", "classes", "app.inc.php"
            )
            if os.path.exists(main_file):
                with open(main_file, "r", encoding="utf-8") as file:
                    content = file.read()

                # Look for the specific pattern: define('ISPC_APP_VERSION',
                # '3.2.11p1');
                pattern = (
                    r"define\s*\(\s*['\"]ISPC_APP_VERSION['\"]\s*,"
                    r"\s*['\"]([^'\"]+)['\"]\s*\)"
                )
                version_match = re.search(pattern, content)
                if version_match:
                    return version_match.group(1)
    except Exception:
        pass

    return "unknown"


def _get_configured_services():
    """Helper function to determine which services are configured in
    ISPConfig."""
    services = []

    # Check for common ISPConfig configuration files that indicate
    # enabled services
    config_file_path = "/usr/local/ispconfig/server/lib/config.inc.php"

    if os.path.exists(config_file_path):
        try:
            with open(config_file_path, "r", encoding="utf-8") as file:
                content = file.read()

            # Look for service configurations
            apache_pattern = r"$conf\[['\"]apache['\"]\]"
            if re.search(apache_pattern, content) or "apache" in content.lower():
                services.append("apache")
            nginx_pattern = r"$conf\[['\"]nginx['\"]\]"
            if re.search(nginx_pattern, content) or "nginx" in content.lower():
                services.append("nginx")
            mysql_pattern = r"$conf\[['\"]mysql['\"]\]"
            if (
                re.search(mysql_pattern, content)
                or "mysql" in content.lower()
                or "mariadb" in content.lower()
            ):
                services.append("mysql")
            php_pattern = r"$conf\[['\"]php['\"]\]"
            if re.search(php_pattern, content) or "php" in content.lower():
                services.append("php")
            mail_pattern = r"$conf\[['\"]mail['\"]\]"
            if (
                re.search(mail_pattern, content)
                or "mail" in content.lower()
                or "postfix" in content.lower()
            ):
                services.append("mail")
            dns_pattern = r"$conf\[['\"]dns['\"]\]"
            if (
                re.search(dns_pattern, content)
                or "dns" in content.lower()
                or "bind" in content.lower()
            ):
                services.append("dns")
            ftp_pattern = r"$conf\[['\"]ftp['\"]\]"
            if (
                re.search(ftp_pattern, content)
                or "ftp" in content.lower()
                or "pureftpd" in content.lower()
            ):
                services.append("ftp")
            firewall_pattern = r"$conf\[['\"]firewall['\"]\]"
            if (
                re.search(firewall_pattern, content)
                or "firewall" in content.lower()
                or "iptables" in content.lower()
            ):
                services.append("firewall")
        except Exception:
            pass

    # Check for installed services by looking at common ISPConfig
    # directories
    ispconfig_dir = "/usr/local/ispconfig"
    if os.path.exists(ispconfig_dir):
        # Check for web server configurations
        apache_conf_path = os.path.join(ispconfig_dir, "server", "conf", "apache")
        nginx_conf_path = os.path.join(ispconfig_dir, "server", "conf", "nginx")
        if os.path.exists(apache_conf_path) or os.path.exists(nginx_conf_path):
            if "apache" not in services:
                services.append("apache")  # Default to apache if config exists
        nginx_conf_full_path = os.path.join(ispconfig_dir, "server", "conf", "nginx")
        if os.path.exists(nginx_conf_full_path):
            if "nginx" not in services:
                services.append("nginx")

    return services


def _get_ispconfig_config():
    """Helper function to extract other ISPConfig configuration details."""
    config = {}

    config_file_path = "/usr/local/ispconfig/server/lib/config.inc.php"

    if os.path.exists(config_file_path):
        try:
            with open(config_file_path, "r", encoding="utf-8") as file:
                content = file.read()

            # Extract server details
            pattern = (
                r"\$conf\[['\"]server_hostname['\"]\]\s*=" r"\s*['\"]([^'\"]+)['\"]"
            )
            server_name_match = re.search(pattern, content)
            if server_name_match:
                config["server_hostname"] = server_name_match.group(1)
            else:
                pattern = r"server_hostname['\"]\s*=>\s*['\"]([^'\"]+)['\"]"
                server_name_alt_match = re.search(pattern, content)
                if server_name_alt_match:
                    config["server_hostname"] = server_name_alt_match.group(1)

            # Extract interface details
            title_pattern = (
                r"\$conf\[['\"]app_title['\"]\]\s*=" r"\s*['\"]([^'\"]+)['\"]"
            )
            app_title_match = re.search(title_pattern, content)
            if app_title_match:
                config["app_title"] = app_title_match.group(1)
            else:
                pattern = r"app_title['\"]\s*=>\s*['\"]([^'\"]+)['\"]"
                app_title_alt_match = re.search(pattern, content)
                if app_title_alt_match:
                    config["app_title"] = app_title_alt_match.group(1)

            # Extract paths
            if re.search(r"ispconfig", content, re.IGNORECASE):
                config["installed"] = True
            else:
                config["installed"] = False

        except Exception:
            pass

    return config
