package isac;

import java.io.IOException;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@SpringBootApplication
@RestController
public class Web {
    private static final int MAX = 48 * 1024 * 1024;
    private final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();

    public static void main(String[] args) { SpringApplication.run(Web.class, args); }

    @RequestMapping(value={"/api/health","/api/models","/api/directions","/api/plan","/api/papers","/api/research","/api/paper/{id:[a-f0-9]{64}}","/api/directions/{topic:[a-f0-9]{32}}/files/{file:[a-f0-9]{64}}"}, method={RequestMethod.GET,RequestMethod.POST})
    ResponseEntity<byte[]> forward(HttpServletRequest incoming) throws IOException {
        byte[] body = incoming.getInputStream().readNBytes(MAX+1);
        if (body.length > MAX) return ResponseEntity.status(413).build();
        var request = HttpRequest.newBuilder(URI.create("http://agent:8000"+incoming.getRequestURI().substring(4)))
            .timeout(Duration.ofSeconds(180)).header("Content-Type","application/json")
            .method(incoming.getMethod(), body.length == 0 ? HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofByteArray(body)).build();
        try {
            var response = client.send(request,HttpResponse.BodyHandlers.ofByteArray());
            return ResponseEntity.status(response.statusCode())
                .header("Content-Type",response.headers().firstValue("Content-Type").orElse("application/json"))
                .header("X-Content-Type-Options","nosniff")
                .body(response.body());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return ResponseEntity.status(503).build();
        } catch (IOException e) {
            return ResponseEntity.status(503).build();
        }
    }
}
