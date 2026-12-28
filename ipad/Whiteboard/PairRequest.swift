import Foundation

/// 和一台 Mac 配对的两个请求（whiteboard/routes/pairing.py）。回答都在主线程上给。
enum PairRequest {
    /// 两边同步的办法合不合得上（whiteboard/pairing.py 的 PROTOCOL）
    static let version = 1

    enum Failure: Error, Equatable {
        case unreachable
        case wrongCode
        case expiredCode
        case macTooOld
        case appTooOld
        case macFull
    }

    /// 请 Mac 显示二维码。成功时说它现在是不是真的显示着。
    static func ask(_ mac: MacAddress, as name: String, done: @escaping (Result<Bool, Failure>) -> Void) {
        post(mac, "/api/pair/ask", ["name": name]) { answer in
            done(answer.map { $0["shown"] as? Bool ?? false })
        }
    }

    /// 用二维码里的密语或者六位数字换密钥。``origin``：页面以后一直用的主机名。
    static func claim(
        _ mac: MacAddress, code: String, as name: String, origin: String, done: @escaping (Result<Paired, Failure>) -> Void
    ) {
        let body: [String: Any] = ["code": code, "device": Paired.device, "name": name, "protocol": version]
        post(mac, "/api/pair", body) { answer in
            done(answer.flatMap { said in
                guard let key = said["key"] as? String, !key.isEmpty, let library = said["library"] as? String else {
                    return .failure(.macTooOld)
                }
                let known = said["name"] as? String ?? mac.name ?? mac.host
                return .success(Paired(
                    origin: origin, host: mac.host, port: mac.port, name: known, library: library, key: key
                ))
            })
        }
    }

    private static func post(
        _ mac: MacAddress, _ path: String, _ body: [String: Any], done: @escaping (Result<[String: Any], Failure>) -> Void
    ) {
        var request = URLRequest(url: mac.url(path), cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.httpMethod = "POST"
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        URLSession.shared.dataTask(with: request) { data, response, error in
            let said = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any] ?? [:]
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            if status != 200 {
                NSLog("白板外壳：PairRequest %@ %@ 回答 %d %@", mac.label, path, status, error?.localizedDescription ?? "")
            }
            let answer = PairRequest.read(status, said)
            DispatchQueue.main.async { done(answer) }
        }.resume()
    }

    static func read(_ status: Int, _ said: [String: Any]) -> Result<[String: Any], Failure> {
        switch status {
        case 200: return .success(said)
        case 0: return .failure(.unreachable)
        case 403: return .failure(said["reason"] as? String == "over" ? .expiredCode : .wrongCode)
        case 409: return .failure((said["protocol"] as? Int ?? 0) > version ? .appTooOld : .macTooOld)
        case 507: return .failure(.macFull)
        default: return .failure(.macTooOld) // 没有这个接口的旧版本回 404
        }
    }
}
