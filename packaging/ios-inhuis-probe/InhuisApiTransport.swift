// Included in the generated Capacitor App target, never in the web bundle.
import Foundation
import Capacitor

private final class InhuisNoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

@objc(InhuisApiTransportPlugin)
public final class InhuisApiTransportPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "InhuisApiTransportPlugin"
    public let jsName = "InhuisApiTransport"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "request", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "cancel", returnType: CAPPluginReturnPromise)
    ]
    private let maxBytes = 32 * 1024 * 1024
    private let methods: Set<String> = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    private let requestHeaders: Set<String> = [
        "accept", "content-type", "cache-control", "pragma", "if-none-match", "if-modified-since",
        "x-inhuis-expected-user", "x-inhuis-expected-household", "x-inhuis-retailer-run",
        "x-inhuis-install", "x-inhuis-filename"
    ]
    private let responseHeaders: Set<String> = [
        "content-type", "content-disposition", "cache-control", "etag", "last-modified", "retry-after"
    ]
    private let lock = NSLock()
    private var tasks: [UUID: URLSessionDataTask] = [:]
    // The ephemeral cookie jar is separate from WKWebView and its JS cookie APIs.
    // The backend remains the sole session authority. A killed process requires login.
    private let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = true
        config.httpCookieAcceptPolicy = .always
        config.urlCache = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: config, delegate: InhuisNoRedirect(), delegateQueue: nil)
    }()

    private func endpoint(_ path: String) -> URL? {
        guard let value = Bundle.main.object(forInfoDictionaryKey: "InhuisBackendOrigin") as? String,
              let base = URLComponents(string: value),
              base.scheme == "https", let host = base.host, !host.isEmpty,
              base.user == nil, base.password == nil, base.query == nil, base.fragment == nil,
              base.path.isEmpty || base.path == "/",
              path.hasPrefix("/api/"), !path.contains("#"), !path.contains("\\"),
              let relative = URLComponents(string: path), relative.scheme == nil, relative.host == nil,
              let decoded = relative.percentEncodedPath.removingPercentEncoding,
              decoded.hasPrefix("/api/"), !decoded.contains("//"), !decoded.contains("\\"),
              !decoded.contains("%"), !decoded.split(separator: "/").contains(where: { $0 == "." || $0 == ".." })
        else { return nil }
        // Never allow encoded delimiters to change the path hierarchy.
        if relative.percentEncodedPath.range(of: "%2f", options: .caseInsensitive) != nil { return nil }
        var target = base
        target.percentEncodedPath = relative.percentEncodedPath
        target.percentEncodedQuery = relative.percentEncodedQuery
        return target.url
    }

    @objc public func request(_ call: CAPPluginCall) {
        guard let id = call.getString("requestId").flatMap(UUID.init(uuidString:)),
              let path = call.getString("path"), let url = endpoint(path),
              let method = call.getString("method"), methods.contains(method),
              let encoded = call.getString("body"), encoded.utf8.count <= ((maxBytes + 2) / 3) * 4,
              let body = Data(base64Encoded: encoded), body.count <= maxBytes,
              let headers = call.getObject("headers") else {
            call.reject("Invalid Inhuis API request")
            return
        }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 60)
        req.httpMethod = method
        for (name, value) in headers {
            guard requestHeaders.contains(name.lowercased()), let text = value as? String,
                  !text.contains("\r"), !text.contains("\n") else {
                call.reject("Invalid Inhuis API header")
                return
            }
            req.setValue(text, forHTTPHeaderField: name)
        }
        if !body.isEmpty {
            guard method != "GET" && method != "HEAD" else {
                call.reject("Invalid Inhuis API body")
                return
            }
            req.httpBody = body
        }
        let transport = session
        lock.lock()
        guard tasks[id] == nil else {
            lock.unlock()
            call.reject("Duplicate Inhuis request")
            return
        }
        let task = transport.dataTask(with: req) { [weak self] data, response, error in
            guard let self = self else { call.reject("Inhuis API unavailable"); return }
            self.lock.lock()
            self.tasks.removeValue(forKey: id)
            self.lock.unlock()
            guard error == nil, let response = response as? HTTPURLResponse, let data = data,
                  response.url == url, data.count <= self.maxBytes,
                  !(300...399).contains(response.statusCode) || response.statusCode == 304 else {
                call.reject("Inhuis HTTPS request failed")
                return
            }
            // Refuse a backend that attempts to downgrade the established session cookie.
            if let jar = transport.configuration.httpCookieStorage {
                for cookie in jar.cookies(for: url) ?? [] where cookie.name == "rezzerv_session" {
                    if !cookie.isSecure || !cookie.isHTTPOnly {
                        jar.deleteCookie(cookie)
                        call.reject("Insecure Inhuis session cookie")
                        return
                    }
                }
            }
            var safeHeaders: [String: String] = [:]
            for (name, value) in response.allHeaderFields {
                if let key = name as? String, self.responseHeaders.contains(key.lowercased()),
                   let text = value as? String {
                    safeHeaders[key.lowercased()] = text
                }
            }
            // No Set-Cookie, Cookie, credentials, response URL or TLS error details cross the bridge.
            call.resolve(["status": response.statusCode, "headers": safeHeaders, "body": data.base64EncodedString()])
        }
        tasks[id] = task
        lock.unlock()
        task.resume()
    }

    @objc public func cancel(_ call: CAPPluginCall) {
        guard let id = call.getString("requestId").flatMap(UUID.init(uuidString:)) else {
            call.reject("Invalid Inhuis request ID")
            return
        }
        lock.lock()
        let task = tasks[id]
        lock.unlock()
        task?.cancel()
        call.resolve()
    }
}

@objc(InhuisBridgeViewController)
public final class InhuisBridgeViewController: CAPBridgeViewController {
    public override func capacitorDidLoad() {
        bridge?.registerPluginInstance(InhuisApiTransportPlugin())
    }
}
